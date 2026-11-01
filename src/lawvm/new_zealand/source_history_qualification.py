"""Bounded New Zealand source-history qualification.

The NZ frontend already retains a useful *source-version* surface:
``version_diff`` carries API version labels and XML locators, while
``source_tree`` retains typed history-note witnesses and structural changes.
Those objects are source evidence, not substrate manifestations, unit
revisions, correction events, or source-policy results.

This module is deliberately a read-only crosswalk over that existing surface.
It records the observed version pair and the structural diff, then retains the
owner commitments still missing before SM7/SM-F can claim a source account.
It does not construct ``SourceRecord``/``SourceManifestation`` objects, derive
identity from a locator or XML path, select a current source, classify an
official correction, or call replay.
"""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.new_zealand.source_tree import NZSourceDocument
from lawvm.new_zealand.version_diff import (
    NZNodeChange,
    NZVersionDiff,
    diff_source_documents,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA: Final[str] = (
    "lawvm.new_zealand.source_history_qualification.internal.v0"
)
NZ_SOURCE_HISTORY_QUALIFICATION_RULE_ID: Final[str] = (
    "nz.source_history.version_surface_owner_audit.v1"
)
_REPORT_DOMAIN: Final[str] = "nz.source_history_qualification.v0"


class NZSourceHistoryQualificationError(ValueError):
    """Malformed NZ source-history qualification input."""


class NZSourceHistoryQualificationStatus(StrEnum):
    """Status of the bounded NZ source-version crosswalk."""

    BLOCKED_MISSING_OWNER = "blocked_missing_owner"


class NZSourceHistoryRequirementCode(StrEnum):
    """Closed owner vocabulary for the NZ source-history audit."""

    SOURCE_ACCOUNT_OWNER_MISSING = "NZ.SOURCE_ACCOUNT_OWNER_MISSING"
    EXPECTED_UNIVERSE_OWNER_MISSING = "NZ.EXPECTED_UNIVERSE_OWNER_MISSING"
    MANIFESTATION_BINDING_OWNER_MISSING = "NZ.MANIFESTATION_BINDING_OWNER_MISSING"
    UNIT_REVISION_OWNER_MISSING = "NZ.UNIT_REVISION_OWNER_MISSING"
    TOTAL_DELTA_OWNER_MISSING = "NZ.TOTAL_DELTA_OWNER_MISSING"
    CORRECTION_EVENT_OWNER_MISSING = "NZ.CORRECTION_EVENT_OWNER_MISSING"
    RAW_WITNESS_RETENTION_OWNER_MISSING = "NZ.RAW_WITNESS_RETENTION_OWNER_MISSING"
    SOURCE_POLICY_OWNER_MISSING = "NZ.SOURCE_POLICY_OWNER_MISSING"
    CURRENTNESS_OWNER_MISSING = "NZ.CURRENTNESS_OWNER_MISSING"


class NZObservedChangeKind(StrEnum):
    """Change labels emitted by the structural diff.

    ``ambiguous`` is an unresolved correspondence side, not a known
    added, removed, or changed identity pair.
    """

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"
    AMBIGUOUS = "ambiguous"


def _text(value: object, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise NZSourceHistoryQualificationError(
            f"{field_name} must be non-empty stripped text"
        )
    return value


def _text_tuple(values: object, field_name: str) -> tuple[str, ...]:
    if type(values) is not tuple:
        raise NZSourceHistoryQualificationError(
            f"{field_name} must be tuple[str, ...]"
        )
    result: list[str] = []
    for value in values:
        result.append(_text(value, field_name))
    return tuple(result)


def _count(value: object, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise NZSourceHistoryQualificationError(
            f"{field_name} must be a non-negative integer"
        )
    return value


@dataclass(frozen=True, slots=True)
class NZSourceVersionFacts:
    """Observed NZ version metadata; not a substrate manifestation identity."""

    version_id: str
    xml_locator: str
    version_date: str
    node_count: int
    history_witness_count: int
    history_operation_kinds: tuple[str, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.version_id, "version.version_id")
        _text(self.xml_locator, "version.xml_locator")
        if type(self.version_date) is not str or self.version_date != self.version_date.strip():
            raise NZSourceHistoryQualificationError(
                "version.version_date must be stripped text"
            )
        _count(self.node_count, "version.node_count")
        _count(self.history_witness_count, "version.history_witness_count")
        object.__setattr__(
            self,
            "history_operation_kinds",
            _text_tuple(self.history_operation_kinds, "version.history_operation_kinds"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA + ".version",
            "version_id": self.version_id,
            "xml_locator": self.xml_locator,
            "version_date": self.version_date,
            "node_count": self.node_count,
            "history_witness_count": self.history_witness_count,
            "history_operation_kinds": list(self.history_operation_kinds),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class NZSourceChangeFacts:
    """One typed source-tree change witness from ``NZVersionDiff``."""

    path: tuple[str, ...]
    change_kind: NZObservedChangeKind
    before_xml_id: str = ""
    after_xml_id: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.path) is not tuple or not self.path:
            raise NZSourceHistoryQualificationError(
                "change.path must be a non-empty tuple[str, ...]"
            )
        object.__setattr__(self, "path", _text_tuple(self.path, "change.path"))
        if not isinstance(self.change_kind, NZObservedChangeKind):
            raise NZSourceHistoryQualificationError(
                "change.change_kind must be NZObservedChangeKind"
            )
        for field_name, value in (
            ("before_xml_id", self.before_xml_id),
            ("after_xml_id", self.after_xml_id),
        ):
            if type(value) is not str or value != value.strip():
                raise NZSourceHistoryQualificationError(
                    f"change.{field_name} must be stripped text"
                )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA + ".change",
            "path": list(self.path),
            "change_kind": self.change_kind.value,
            "before_xml_id": self.before_xml_id,
            "after_xml_id": self.after_xml_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class NZSourceChangeCount:
    """Count of one observed diff label, retained without a dynamic map."""

    change_kind: NZObservedChangeKind
    count: int

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.change_kind, NZObservedChangeKind):
            raise NZSourceHistoryQualificationError(
                "change_count.change_kind must be NZObservedChangeKind"
            )
        _count(self.count, "change_count.count")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA + ".change_count",
            "change_kind": self.change_kind.value,
            "count": self.count,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class NZSourceHistoryFacts:
    """The source/version evidence exposed by the bounded crosswalk."""

    work_id: str
    before: NZSourceVersionFacts
    after: NZSourceVersionFacts
    changes: tuple[NZSourceChangeFacts, ...]
    change_counts: tuple[NZSourceChangeCount, ...]
    correspondence_complete: bool = True
    order_inverted: bool = False

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.work_id, "facts.work_id")
        if type(self.before) is not NZSourceVersionFacts:
            raise NZSourceHistoryQualificationError(
                "facts.before must be NZSourceVersionFacts"
            )
        if type(self.after) is not NZSourceVersionFacts:
            raise NZSourceHistoryQualificationError(
                "facts.after must be NZSourceVersionFacts"
            )
        if type(self.changes) is not tuple or any(
            type(item) is not NZSourceChangeFacts for item in self.changes
        ):
            raise NZSourceHistoryQualificationError(
                "facts.changes must be tuple[NZSourceChangeFacts, ...]"
            )
        if type(self.change_counts) is not tuple or any(
            type(item) is not NZSourceChangeCount for item in self.change_counts
        ):
            raise NZSourceHistoryQualificationError(
                "facts.change_counts must be tuple[NZSourceChangeCount, ...]"
            )
        if type(self.correspondence_complete) is not bool:
            raise NZSourceHistoryQualificationError(
                "facts.correspondence_complete must be bool"
            )
        if type(self.order_inverted) is not bool:
            raise NZSourceHistoryQualificationError(
                "facts.order_inverted must be bool"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA + ".facts",
            "work_id": self.work_id,
            "before": self.before.to_canonical_dict(),
            "after": self.after.to_canonical_dict(),
            "changes": [change.to_canonical_dict() for change in self.changes],
            "change_counts": [
                count.to_canonical_dict() for count in self.change_counts
            ],
            "correspondence_complete": self.correspondence_complete,
            "order_inverted": self.order_inverted,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    @property
    def facts_root(self) -> str:
        return leaf_hash(_REPORT_DOMAIN + ".facts", self.to_canonical_dict())


@dataclass(frozen=True, slots=True)
class NZSourceHistoryRequirement:
    """One exact missing source-history owner commitment."""

    code: NZSourceHistoryRequirementCode
    subject: str
    detail: str
    evidence_refs: tuple[str, ...]
    requirement_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, NZSourceHistoryRequirementCode):
            raise NZSourceHistoryQualificationError(
                "requirement.code must be NZSourceHistoryRequirementCode"
            )
        _text(self.subject, "requirement.subject")
        _text(self.detail, "requirement.detail")
        refs = _text_tuple(self.evidence_refs, "requirement.evidence_refs")
        if not refs:
            raise NZSourceHistoryQualificationError(
                "requirement.evidence_refs must retain a typed witness"
            )
        object.__setattr__(self, "evidence_refs", refs)
        object.__setattr__(
            self,
            "requirement_id",
            leaf_hash(_REPORT_DOMAIN + ".requirement", self.to_canonical_dict()),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA + ".requirement",
            "code": self.code.value,
            "subject": self.subject,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class NZSourceHistoryQualificationReport:
    """Read-only NZ source-version report; never a source-account permit."""

    status: NZSourceHistoryQualificationStatus
    source_facts: NZSourceHistoryFacts
    requirements: tuple[NZSourceHistoryRequirement, ...]
    rule_id: str = NZ_SOURCE_HISTORY_QUALIFICATION_RULE_ID
    report_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, NZSourceHistoryQualificationStatus):
            raise NZSourceHistoryQualificationError(
                "report.status must be NZSourceHistoryQualificationStatus"
            )
        if type(self.source_facts) is not NZSourceHistoryFacts:
            raise NZSourceHistoryQualificationError(
                "report.source_facts must be NZSourceHistoryFacts"
            )
        if type(self.requirements) is not tuple or any(
            type(item) is not NZSourceHistoryRequirement
            for item in self.requirements
        ):
            raise NZSourceHistoryQualificationError(
                "report.requirements must be typed tuple"
            )
        if not self.requirements:
            raise NZSourceHistoryQualificationError(
                "report.requirements must retain missing owners"
            )
        if self.rule_id != NZ_SOURCE_HISTORY_QUALIFICATION_RULE_ID:
            raise NZSourceHistoryQualificationError(
                "report.rule_id is outside the registered audit lane"
            )
        object.__setattr__(
            self,
            "report_root",
            leaf_hash(_REPORT_DOMAIN + ".report", self._body()),
        )

    @property
    def qualified(self) -> bool:
        """The crosswalk remains blocked until the listed owners exist."""

        return False

    def has_requirement(self, code: NZSourceHistoryRequirementCode) -> bool:
        if not isinstance(code, NZSourceHistoryRequirementCode):
            raise NZSourceHistoryQualificationError(
                "code must be NZSourceHistoryRequirementCode"
            )
        return any(item.code is code for item in self.requirements)

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA,
            "rule_id": self.rule_id,
            "status": self.status.value,
            "source_facts": self.source_facts.to_canonical_dict(),
            "requirements": [
                item.to_canonical_dict() for item in self.requirements
            ],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "report_root": self.report_root}


def _history_facts(document: NZSourceDocument) -> tuple[int, tuple[str, ...]]:
    witnesses = [
        witness
        for node in document.nodes
        for witness in node.history
    ]
    witnesses.extend(document.document_history)
    operations = tuple(sorted({witness.operation for witness in witnesses if witness.operation}))
    return len(witnesses), operations


def _version_facts(document: NZSourceDocument) -> NZSourceVersionFacts:
    version_id = _text(document.version_id, "document.version_id")
    locator = _text(document.xml_locator, "document.xml_locator")
    version_date = version_id.rsplit("_en_", 1)[-1] if "_en_" in version_id else ""
    history_count, operations = _history_facts(document)
    return NZSourceVersionFacts(
        version_id=version_id,
        xml_locator=locator,
        version_date=version_date,
        node_count=len(document.nodes),
        history_witness_count=history_count,
        history_operation_kinds=operations,
    )


def _change_facts(change: NZNodeChange) -> NZSourceChangeFacts:
    try:
        kind = NZObservedChangeKind(change.change_type)
    except ValueError as exc:
        raise NZSourceHistoryQualificationError(
            f"unsupported NZ source diff change kind: {change.change_type!r}"
        ) from exc
    return NZSourceChangeFacts(
        path=change.path,
        change_kind=kind,
        before_xml_id=change.before_xml_id,
        after_xml_id=change.after_xml_id,
    )


def _change_counts(changes: tuple[NZSourceChangeFacts, ...]) -> tuple[NZSourceChangeCount, ...]:
    counts = Counter(change.change_kind for change in changes)
    return tuple(
        NZSourceChangeCount(kind, counts[kind])
        for kind in NZObservedChangeKind
        if counts[kind]
    )


def _requirement(
    code: NZSourceHistoryRequirementCode,
    *,
    work_id: str,
    before: NZSourceVersionFacts,
    after: NZSourceVersionFacts,
    detail: str,
) -> NZSourceHistoryRequirement:
    return NZSourceHistoryRequirement(
        code=code,
        subject=work_id,
        detail=detail,
        evidence_refs=(
            f"nz:version:{before.version_id}",
            f"nz:version:{after.version_id}",
        ),
    )


def qualify_nz_source_history(
    *,
    work_id: str,
    before: NZSourceDocument,
    after: NZSourceDocument,
    diff: NZVersionDiff | None = None,
) -> NZSourceHistoryQualificationReport:
    """Project one NZ version pair into a blocked source-history report.

    ``diff`` is caller-supplied when it came from an archive comparison.  When
    omitted, this function computes the existing typed structural diff.  If a
    supplied diff disagrees with that re-computation, the crosswalk fails loud;
    it never trusts a mismatched report or silently broadens a target.
    """

    work_id = _text(work_id, "work_id")
    if type(before) is not NZSourceDocument or type(after) is not NZSourceDocument:
        raise NZSourceHistoryQualificationError(
            "before and after must be NZSourceDocument instances"
        )
    before_facts = _version_facts(before)
    after_facts = _version_facts(after)
    observed_diff = diff_source_documents(before, after)
    if diff is not None and type(diff) is not NZVersionDiff:
        raise NZSourceHistoryQualificationError("diff must be NZVersionDiff or None")
    if diff is not None and diff != observed_diff:
        raise NZSourceHistoryQualificationError(
            "supplied NZVersionDiff does not match the typed source documents"
        )
    selected_diff = observed_diff if diff is None else diff
    if (
        selected_diff.before_version_id != before_facts.version_id
        or selected_diff.after_version_id != after_facts.version_id
        or selected_diff.before_xml_locator != before_facts.xml_locator
        or selected_diff.after_xml_locator != after_facts.xml_locator
    ):
        raise NZSourceHistoryQualificationError(
            "NZVersionDiff endpoints do not match source document version facts"
        )
    changes = tuple(_change_facts(change) for change in selected_diff.changes)
    facts = NZSourceHistoryFacts(
        work_id=work_id,
        before=before_facts,
        after=after_facts,
        changes=changes,
        change_counts=_change_counts(changes),
        correspondence_complete=selected_diff.correspondence_complete,
        order_inverted=selected_diff.order_inverted,
    )
    requirements = tuple(
        _requirement(
            code,
            work_id=work_id,
            before=before_facts,
            after=after_facts,
            detail=detail,
        )
        for code, detail in (
            (
                NZSourceHistoryRequirementCode.SOURCE_ACCOUNT_OWNER_MISSING,
                "NZ API version inventory and source-tree witnesses are not an append-only SourceAccount or SourceAccountHead.",
            ),
            (
                NZSourceHistoryRequirementCode.EXPECTED_UNIVERSE_OWNER_MISSING,
                "No independently supplied expected source-account/event universe is bound to this version pair.",
            ),
            (
                NZSourceHistoryRequirementCode.MANIFESTATION_BINDING_OWNER_MISSING,
                "NZArchivedVersion exposes version labels and XML locators, but no substrate SourceRecord/SourceManifestation binding is supplied.",
            ),
            (
                NZSourceHistoryRequirementCode.UNIT_REVISION_OWNER_MISSING,
                "NZSourceDocument paths and XML ids are parsed source coordinates, not SourceUnitCoordinate/SourceUnitRevision identities or a migration crosswalk.",
            ),
            (
                NZSourceHistoryRequirementCode.TOTAL_DELTA_OWNER_MISSING,
                "NZVersionDiff reports known added/removed/changed paths and a correspondence frontier. Ambiguous correspondence and identity-pair order conflicts are not equivalence. The diff does not prove exactly-once old/new populations or the seven total delta relations.",
            ),
            (
                NZSourceHistoryRequirementCode.CORRECTION_EVENT_OWNER_MISSING,
                "History-note operation witnesses and structural changes do not classify keeper republication, extraction revision, or official corrigendum/legal effect.",
            ),
            (
                NZSourceHistoryRequirementCode.RAW_WITNESS_RETENTION_OWNER_MISSING,
                "This projection carries parsed locators and version labels but no retained raw-byte digest/availability commitment for either endpoint.",
            ),
            (
                NZSourceHistoryRequirementCode.SOURCE_POLICY_OWNER_MISSING,
                "Version-date windows are source-version brackets, not a pinned/latest source-policy result with an account head.",
            ),
            (
                NZSourceHistoryRequirementCode.CURRENTNESS_OWNER_MISSING,
                "No account-head comparison establishes exact currentness, history-advanced membership, or historical checkability; version dates are not legal effective dates.",
            ),
        )
    )
    return NZSourceHistoryQualificationReport(
        status=NZSourceHistoryQualificationStatus.BLOCKED_MISSING_OWNER,
        source_facts=facts,
        requirements=requirements,
    )


__all__ = [
    "NZObservedChangeKind",
    "NZSourceChangeCount",
    "NZSourceChangeFacts",
    "NZSourceHistoryFacts",
    "NZSourceHistoryQualificationError",
    "NZSourceHistoryQualificationReport",
    "NZSourceHistoryQualificationStatus",
    "NZSourceHistoryRequirement",
    "NZSourceHistoryRequirementCode",
    "NZSourceVersionFacts",
    "NZ_SOURCE_HISTORY_QUALIFICATION_RULE_ID",
    "NZ_SOURCE_HISTORY_QUALIFICATION_SCHEMA",
    "qualify_nz_source_history",
]
