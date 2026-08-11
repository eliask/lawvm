"""Typed, detached scope facts for Finland cited-version queries.

The ordinary FI cited-version path used to answer a narrow question (which
chapter/part owns each cited section) by recursively running the complete
frontend compiler.  This module is the smaller source-stage product for that
question.  It is deliberately conservative: facts are emitted from already
typed ``AmendmentOp`` targets, and a state-bound projection succeeds only when
the current topology proves one exact chapter path for every fact.  Any shape
that needs insertion ordering, container elaboration, duplicate resolution, or
another frontend rule declines to the reference compiler.

The artifact is a query/evidence carrier, not replay authority.  It contains
no XML root, callback, ``ReplayState``, or executable operation.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.helpers import _expand_section_range, _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.scoped_section_resolver import section_paths_for_label


ScopeFactDependence = Literal[
    "source_explicit",
    "state_bound_live_unique",
    "source_body_unique",
]
ScopeProjectionStatus = Literal["complete", "declined"]

_SOURCE_EXPLICIT_RULE_ID = "fi_cited_scope_source_explicit"
_LIVE_UNIQUE_RULE_ID = "fi_cited_scope_live_unique"
_SOURCE_BODY_UNIQUE_RULE_ID = "fi_body_chapter_scope_from_source_body"

# A compact, typed view of the exact topology index needed by this artifact.
# Paths are canonical structural paths; runtime node handles and ordinals never
# cross this boundary.
ProvisionIndex = Mapping[
    tuple[str, str],
    Iterable[tuple[tuple[str, str], ...]],
]


def _source_digest(source_bytes: bytes | None) -> str:
    if source_bytes is None:
        return ""
    if type(source_bytes) is not bytes:
        raise TypeError("cited scope source bytes must be bytes")
    return f"sha256:{hashlib.sha256(source_bytes).hexdigest()}"


@dataclass(frozen=True, slots=True)
class CitedScopeFact:
    """One typed section-scope candidate owned by a cited source operation."""

    section: str
    part: str | None
    chapter: str | None
    operation: str
    dependence: ScopeFactDependence
    source_span: tuple[int, int] | None = None
    rule_id: str = "fi_cited_scope_typed_target"

    def __post_init__(self) -> None:
        section = _norm_num_token(self.section)
        if not section:
            raise ValueError("cited scope fact requires a normalized section")
        object.__setattr__(self, "section", section)
        if self.part is not None:
            part = _norm_num_token(self.part)
            object.__setattr__(self, "part", part or None)
        if self.chapter is not None:
            chapter = _norm_num_token(self.chapter)
            object.__setattr__(self, "chapter", chapter or None)
        if type(self.operation) is not str or not self.operation:
            raise TypeError("cited scope fact operation must be a non-empty string")
        if self.dependence not in {
            "source_explicit",
            "state_bound_live_unique",
            "source_body_unique",
        }:
            raise ValueError(f"unknown cited scope dependence: {self.dependence!r}")
        if type(self.rule_id) is not str or not self.rule_id:
            raise ValueError("cited scope fact rule_id must be non-empty")
        if self.source_span is not None:
            if (
                type(self.source_span) is not tuple
                or len(self.source_span) != 2
                or any(type(value) is not int for value in self.source_span)
                or self.source_span[0] < 0
                or self.source_span[1] <= self.source_span[0]
            ):
                raise ValueError("cited scope source_span must be a non-empty span")


@dataclass(frozen=True, slots=True)
class CitedVersionScopeArtifact:
    """Complete source-stage scope table for one cited version.

    ``facts`` retains every typed section operation considered by the stage.
    A later validator may project it onto one exact current topology, but the
    artifact itself never selects a target and never authorizes replay.
    """

    cited_id: str
    source_sha256: str
    facts: tuple[CitedScopeFact, ...]
    declined_reason: str | None = None

    def __post_init__(self) -> None:
        if type(self.cited_id) is not str or not self.cited_id:
            raise ValueError("cited scope artifact requires cited_id")
        if type(self.source_sha256) is not str:
            raise TypeError("cited scope artifact source_sha256 must be a string")
        if type(self.facts) is not tuple or not all(
            isinstance(fact, CitedScopeFact) for fact in self.facts
        ):
            raise TypeError("cited scope artifact facts must be a tuple of CitedScopeFact")
        if self.declined_reason is not None and (
            type(self.declined_reason) is not str or not self.declined_reason
        ):
            raise ValueError("cited scope artifact declined_reason must be non-empty")

    @property
    def complete(self) -> bool:
        return bool(self.facts) and self.declined_reason is None

    @classmethod
    def _declined(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        reason: str,
        facts: Iterable[CitedScopeFact] = (),
    ) -> "CitedVersionScopeArtifact":
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
            declined_reason=reason,
        )

    @classmethod
    def from_operations(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        operations: Iterable[AmendmentOp],
    ) -> "CitedVersionScopeArtifact":
        """Build a conservative artifact from canonical typed operation targets.

        A whole-section insert is intentionally declined: its chapter can be
        determined by source-body/container and sibling ordering rules that are
        not a sufficient statistic in this small artifact.  The reference
        compiler remains the owner for that lane.
        """

        facts: list[CitedScopeFact] = []
        for operation in operations:
            target = operation.target_cols
            if target.target_unit_kind != "section" or not target.target_section:
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="non-section cited operation requires full elaboration",
                )
            if (
                operation.op_type is OpType.INSERT
                and target.target_paragraph is None
                and not target.target_item
                and not target.target_special
            ):
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="whole-section insert scope is order/container dependent",
                )
            source_span = None
            if operation.lo is not None and operation.lo.parse_witness is not None:
                source_span = operation.lo.parse_witness.source_span
            facts.append(
                CitedScopeFact(
                    section=target.target_section,
                    part=target.target_part,
                    chapter=target.target_chapter,
                    operation=operation.op_type.value,
                    dependence=(
                        "source_explicit"
                        if target.target_chapter or target.target_part
                        else "state_bound_live_unique"
                    ),
                    source_span=source_span,
                    rule_id=(
                        _SOURCE_EXPLICIT_RULE_ID
                        if target.target_chapter or target.target_part
                        else _LIVE_UNIQUE_RULE_ID
                    ),
                )
            )
        if not facts:
            return cls._declined(
                cited_id=cited_id,
                source_bytes=source_bytes,
                reason="cited parse emitted no section operations",
            )
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
        )

    @classmethod
    def from_legal_operations(
        cls,
        *,
        cited_id: str,
        source_bytes: bytes | None,
        operations: Iterable[LegalOperation],
        body_chapter_scopes: Mapping[tuple[str, str | None], str] | None = None,
    ) -> "CitedVersionScopeArtifact":
        """Build the same conservative artifact directly at the typed LO waist.

        The cited-scope query consumes parser-owned ``LegalOperation`` values;
        converting each one through the Finland compatibility-shell
        ``AmendmentOp`` would repeat a constructor, selector projection, and
        provenance fold before the query can read its section address.  This
        constructor intentionally copies only the fields owned by the
        artifact.  Unsupported actions, malformed/ranged targets, or
        descendant/container-sensitive inserts decline to the incumbent
        compiler instead of guessing.
        """

        supported_actions = {
            StructuralAction.REPLACE,
            StructuralAction.REPEAL,
            StructuralAction.INSERT,
            StructuralAction.RENUMBER,
            StructuralAction.HEADING_REPLACE,
            StructuralAction.META,
            StructuralAction.TEXT_PATCH,
        }
        facts: list[CitedScopeFact] = []
        for operation in operations:
            if operation.action not in supported_actions:
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="unsupported cited action requires full elaboration",
                )
            by_kind: dict[str, list[str]] = {}
            for kind, label in operation.target.path:
                by_kind.setdefault(kind, []).append(label)
            sections = by_kind.get("section", [])
            if len(sections) != 1 or not sections[0]:
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="non-section cited operation requires full elaboration",
                )
            if any(len(values) > 1 for values in by_kind.values()):
                return cls._declined(
                    cited_id=cited_id,
                    source_bytes=source_bytes,
                    facts=facts,
                    reason="duplicate cited address components require full elaboration",
                )
            descendants = set(by_kind).difference({"part", "chapter", "section"})
            whole_section_insert = (
                operation.action is StructuralAction.INSERT
                and not descendants
                and operation.target.special is None
            )
            chapter = by_kind.get("chapter", [None])[0]
            part = by_kind.get("part", [None])[0]
            dependence: ScopeFactDependence
            rule_id: str
            if whole_section_insert:
                if chapter is not None or part is not None:
                    return cls._declined(
                        cited_id=cited_id,
                        source_bytes=source_bytes,
                        facts=facts,
                        reason="whole-section insert scope is order/container dependent",
                    )
                if body_chapter_scopes is None:
                    return cls._declined(
                        cited_id=cited_id,
                        source_bytes=source_bytes,
                        facts=facts,
                        reason="whole-section insert scope lacks source-body witness",
                    )
                body_chapters: set[str] = set()
                for section in _expand_section_range(sections[0]):
                    body_chapter = body_chapter_scopes.get(
                        (_norm_num_token(section), None)
                    )
                    if body_chapter is None:
                        return cls._declined(
                            cited_id=cited_id,
                            source_bytes=source_bytes,
                            facts=facts,
                            reason="whole-section insert lacks one unique source-body chapter",
                        )
                    normalized_body_chapter = _norm_num_token(body_chapter)
                    if not normalized_body_chapter:
                        return cls._declined(
                            cited_id=cited_id,
                            source_bytes=source_bytes,
                            facts=facts,
                            reason="whole-section insert lacks one unique source-body chapter",
                        )
                    body_chapters.add(normalized_body_chapter)
                if len(body_chapters) != 1:
                    return cls._declined(
                        cited_id=cited_id,
                        source_bytes=source_bytes,
                        facts=facts,
                        reason="whole-section insert lacks one unique source-body chapter",
                    )
                chapter = next(iter(body_chapters))
                dependence = "source_body_unique"
                rule_id = _SOURCE_BODY_UNIQUE_RULE_ID
            elif chapter is not None or part is not None:
                dependence = "source_explicit"
                rule_id = _SOURCE_EXPLICIT_RULE_ID
            else:
                dependence = "state_bound_live_unique"
                rule_id = _LIVE_UNIQUE_RULE_ID
            source_span = (
                operation.parse_witness.source_span
                if operation.parse_witness is not None
                else None
            )
            for section in _expand_section_range(sections[0]):
                facts.append(
                    CitedScopeFact(
                        section=section,
                        part=part,
                        chapter=chapter,
                        operation=operation.action.value,
                        dependence=dependence,
                        source_span=source_span,
                        rule_id=rule_id,
                    )
                )
        if not facts:
            return cls._declined(
                cited_id=cited_id,
                source_bytes=source_bytes,
                reason="cited parse emitted no section operations",
            )
        return cls(
            cited_id=cited_id,
            source_sha256=_source_digest(source_bytes),
            facts=tuple(facts),
        )


@dataclass(frozen=True, slots=True)
class CitedScopeProjection:
    """Result of validating one artifact against one exact topology index."""

    status: ScopeProjectionStatus
    scopes: tuple[tuple[str, tuple[str | None, str | None]], ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"complete", "declined"}:
            raise ValueError(f"unknown cited scope projection status: {self.status!r}")
        if self.status == "complete":
            if not self.scopes or self.reason is not None:
                raise ValueError("complete cited scope projection must carry scopes only")
        elif not self.reason or self.scopes:
            raise ValueError("declined cited scope projection must carry one reason only")

    @property
    def scope_map(self) -> dict[str, tuple[str | None, str | None]]:
        return dict(self.scopes)


def project_cited_scope_artifact(
    artifact: CitedVersionScopeArtifact,
    *,
    provision_index: ProvisionIndex,
) -> CitedScopeProjection:
    """Validate an artifact against exact current-state topology facts.

    Every fact must resolve to exactly one section path with exactly one chapter
    and a consistent part/chapter pair.  Missing, duplicate, root-level, and
    conflicting facts decline rather than broadening or choosing by iteration
    order.
    """

    if not isinstance(artifact, CitedVersionScopeArtifact):
        raise TypeError("project_cited_scope_artifact expects CitedVersionScopeArtifact")
    if not artifact.complete:
        return CitedScopeProjection("declined", reason=artifact.declined_reason or "incomplete artifact")

    scopes: dict[str, tuple[str | None, str]] = {}
    for fact in artifact.facts:
        candidates = section_paths_for_label(
            provision_index,
            fact.section,
            target_part=fact.part,
        )
        if len(candidates) != 1:
            return CitedScopeProjection(
                "declined",
                reason=f"section {fact.section!r} is missing or ambiguous in current topology",
            )
        path = candidates[0]
        chapters = tuple(label for kind, label in path if kind == "chapter")
        if len(chapters) != 1:
            return CitedScopeProjection(
                "declined",
                reason=f"section {fact.section!r} does not have one chapter path",
            )
        chapter = _norm_num_token(chapters[0])
        if fact.dependence in {"source_explicit", "source_body_unique"}:
            if fact.dependence == "source_body_unique" and fact.chapter is None:
                return CitedScopeProjection(
                    "declined",
                    reason=f"section {fact.section!r} lacks source-body chapter scope",
                )
            if fact.chapter is not None and _norm_num_token(fact.chapter) != chapter:
                return CitedScopeProjection(
                    "declined",
                    reason=f"section {fact.section!r} conflicts with source chapter scope",
                )
            if fact.part is not None and not any(
                kind == "part" and _norm_num_token(label) == _norm_num_token(fact.part)
                for kind, label in path
            ):
                return CitedScopeProjection(
                    "declined",
                    reason=f"section {fact.section!r} conflicts with source part scope",
                )
        scope = (fact.part, chapter)
        previous = scopes.get(fact.section)
        if previous is not None and previous != scope:
            return CitedScopeProjection(
                "declined",
                reason=f"section {fact.section!r} has conflicting scope candidates",
            )
        scopes[fact.section] = scope
    return CitedScopeProjection(
        "complete",
        scopes=tuple(sorted(scopes.items())),
    )


__all__ = [
    "CitedScopeFact",
    "CitedScopeProjection",
    "CitedVersionScopeArtifact",
    "project_cited_scope_artifact",
]
