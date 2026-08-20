"""Multilingual document and projection invariants.

The semantic comparison waist is the canonical document address (kind plus
normalized label and parent path), not a publisher ``eId``.  A source ``eId``
identifies one occurrence in one manifestation and is therefore retained only
as source evidence/coverage.  The same distinction applies to raw ``NUM``
wording and generated projection identifiers: neither may authorize or define
legal state.

The auditor is deliberately non-mutating and never chooses a winning tree.
Every disagreement is a typed finding.  It is suitable for a streaming corpus
runner: one :class:`DocumentInvariantReport` can be emitted and discarded
before the next statute is parsed, so a large archive does not become a cache
of all parsed source roots.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Literal
from collections.abc import Mapping, Sequence

from lawvm.api.document_projection import (
    DOCUMENT_NON_COORDINATE_KINDS,
    document_address,
    document_occurrence_ordinal,
)
from lawvm.api.domain import FlatDocumentRow
from lawvm.core.ir import IRNode

InvariantSeverity = Literal["error", "warning", "observation"]
InvariantPlane = Literal[
    "semantic",
    "projection",
    "source",
    "cross_expression",
    "presentation",
]

# These are presentation/text leaves rather than legal coordinates.  This is
# intentionally a local projection rule, mirroring the document API's tree
# projection, not a semantic change to IR replay.
_NON_COORDINATE_KINDS = DOCUMENT_NON_COORDINATE_KINDS


@dataclass(frozen=True, slots=True)
class DocumentInvariantFinding:
    """One stable, source-facing invariant finding.

    ``severity=observation`` is intentional for language-local presentation
    differences.  It keeps the difference visible in an audit packet while
    preventing a Swedish/Finnish label spelling from being treated as a legal
    identity failure.
    """

    code: str
    severity: InvariantSeverity
    work_id: str
    language: str
    other_language: str | None = None
    e_id: str | None = None
    address: str | None = None
    detail: str = ""

    @property
    def plane(self) -> InvariantPlane:
        """Return the truth plane that owns this finding.

        The prefix is deliberately derived from the stable finding code so a
        caller cannot accidentally claim a source observation is a semantic
        error by passing an unrelated free-form label.
        """

        if self.code.startswith("DOC.SOURCE."):
            return "source"
        if self.code.startswith("DOC.PRESENTATION."):
            return "presentation"
        if self.code.startswith("DOC.FLAT.") or self.code.startswith("DOC.PROJECTION."):
            return "projection"
        if self.code.startswith("DOC.LANGUAGE.") or self.code.startswith("DOC.CROSS_EXPRESSION."):
            return "cross_expression"
        return "semantic"

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "work_id": self.work_id,
            "language": self.language,
            "other_language": self.other_language,
            "eId": self.e_id,
            "address": self.address,
            "plane": self.plane,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class SourceEidCoverage:
    """Bounded source-identifier coverage for one expression tree.

    Missing source identifiers are an account of the source manifestation,
    not one legal-state warning per node.  Consumers can opt into detailed
    source diagnostics without turning a large archive sweep into an error
    flood.
    """

    language: str
    addressed_node_count: int
    present: int
    absent: int

    def to_jsonable(self) -> dict[str, object]:
        return {
            "language": self.language,
            "addressed_node_count": self.addressed_node_count,
            "present": self.present,
            "absent": self.absent,
        }


@dataclass(frozen=True, slots=True)
class DocumentInvariantReport:
    """Complete audit account for one work and its available languages."""

    work_id: str
    languages: tuple[str, ...]
    node_counts: tuple[tuple[str, int], ...]
    addressed_counts: tuple[tuple[str, int], ...]
    checked_language_pairs: int
    flat_languages: tuple[str, ...]
    findings: tuple[DocumentInvariantFinding, ...]
    source_eid_coverage: tuple[SourceEidCoverage, ...] = ()

    @property
    def error_count(self) -> int:
        return sum(finding.severity == "error" for finding in self.findings)

    @property
    def warning_count(self) -> int:
        return sum(finding.severity == "warning" for finding in self.findings)

    @property
    def observation_count(self) -> int:
        return sum(finding.severity == "observation" for finding in self.findings)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "work_id": self.work_id,
            "languages": list(self.languages),
            "node_counts": {language: count for language, count in self.node_counts},
            "addressed_counts": {
                language: count for language, count in self.addressed_counts
            },
            "checked_language_pairs": self.checked_language_pairs,
            "flat_languages": list(self.flat_languages),
            "source_eid_coverage": [
                coverage.to_jsonable() for coverage in self.source_eid_coverage
            ],
            "counts": {
                "errors": self.error_count,
                "warnings": self.warning_count,
                "observations": self.observation_count,
                "findings": len(self.findings),
            },
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


@dataclass(frozen=True, slots=True)
class _NodeRecord:
    e_id: str | None
    kind: str
    label: str | None
    address: str | None
    kind_path: tuple[str, ...]
    parent_address: str | None
    order: int


@dataclass(frozen=True, slots=True)
class _TreeIndex:
    node_count: int
    addressed_count: int
    records: tuple[_NodeRecord, ...]
    by_e_id: Mapping[str, _NodeRecord]
    by_address: Mapping[str, _NodeRecord]
    address_order: tuple[str, ...]
    source_eid_present: int
    source_eid_absent: int


def audit_document_trees(
    work_id: str,
    trees: Mapping[str, IRNode],
    *,
    flat_rows: Mapping[str, Sequence[FlatDocumentRow]] | None = None,
    raw_num_labels: Mapping[str, Mapping[str, str]] | None = None,
) -> DocumentInvariantReport:
    """Audit one or more language trees and optional flat projections.

    The function compares canonical addresses, structural kind, canonical
    ancestry, and order.  Source ``eId`` and raw ``NUM`` differences remain
    source-plane observations; they never align two language trees or define a
    legal address.  No input tree or row is modified.
    """

    languages = tuple(sorted(trees))
    findings: list[DocumentInvariantFinding] = []
    indexes: dict[str, _TreeIndex] = {}
    for language in languages:
        index = _index_tree(work_id, language, trees[language], findings)
        indexes[language] = index

    for left_language, right_language in combinations(languages, 2):
        _compare_languages(
            work_id,
            left_language,
            right_language,
            indexes[left_language],
            indexes[right_language],
            findings,
        )
        if raw_num_labels is not None:
            _compare_raw_num_labels(
                work_id,
                left_language,
                right_language,
                raw_num_labels.get(left_language, {}),
                raw_num_labels.get(right_language, {}),
                findings,
            )

    flat_languages: tuple[str, ...] = ()
    if flat_rows is not None:
        flat_languages = tuple(sorted(flat_rows))
        for language in flat_languages:
            index = indexes.get(language)
            if index is None:
                findings.append(
                    _finding(
                        "DOC.FLAT.TREE_MISSING",
                        "error",
                        work_id,
                        language,
                        detail="flat rows supplied without a corresponding source tree",
                    )
                )
                continue
            _compare_flat_rows(
                work_id,
                language,
                index,
                flat_rows[language],
                findings,
            )

    return DocumentInvariantReport(
        work_id=work_id,
        languages=languages,
        node_counts=tuple(
            (language, indexes[language].node_count) for language in languages
        ),
        addressed_counts=tuple(
            (language, indexes[language].addressed_count) for language in languages
        ),
        checked_language_pairs=len(languages) * (len(languages) - 1) // 2,
        flat_languages=flat_languages,
        findings=tuple(findings),
        source_eid_coverage=tuple(
            SourceEidCoverage(
                language=language,
                addressed_node_count=indexes[language].addressed_count,
                present=indexes[language].source_eid_present,
                absent=indexes[language].source_eid_absent,
            )
            for language in languages
        ),
    )


def _index_tree(
    work_id: str,
    language: str,
    root: IRNode,
    findings: list[DocumentInvariantFinding],
) -> _TreeIndex:
    records: list[_NodeRecord] = []
    by_e_id: dict[str, _NodeRecord] = {}
    by_address: dict[str, _NodeRecord] = {}
    address_order: list[str] = []
    node_count = 0
    addressed_count = 0
    source_eid_present = 0
    source_eid_absent = 0
    seen_occurrences: dict[tuple[str, str, str], int] = {}

    def visit(
        node: IRNode,
        *,
        prefix: str,
        kind_path: tuple[str, ...],
        parent_address: str | None,
    ) -> None:
        nonlocal addressed_count, node_count, source_eid_present, source_eid_absent
        node_count += 1
        kind = str(node.kind)
        label = node.label
        ordinal = document_occurrence_ordinal(node, prefix, seen_occurrences)
        address = document_address(node, prefix, ordinal=ordinal)
        addressed = address is not None
        next_kind_path = kind_path + ((kind,) if addressed else ())

        raw_e_id = node.attrs.get("eId")
        e_id: str | None
        if raw_e_id is None:
            e_id = None
        elif isinstance(raw_e_id, str) and raw_e_id:
            e_id = raw_e_id
        else:
            e_id = None
            findings.append(
                _finding(
                    "DOC.SOURCE.EID_INVALID",
                    "warning",
                    work_id,
                    language,
                    address=address,
                    detail=(
                        "eId must be a non-empty string; source supplied "
                        f"{type(raw_e_id).__name__}"
                    ),
                )
            )

        if addressed:
            addressed_count += 1
            if e_id is None:
                source_eid_absent += 1
            else:
                source_eid_present += 1
            address_order.append(address)
            if ordinal > 1:
                findings.append(
                    _finding(
                        "DOC.SOURCE.DUPLICATE_LABEL_ORDINALIZED",
                        "warning",
                        work_id,
                        language,
                        e_id=e_id,
                        address=address,
                        detail=(
                            f"repeated {kind}:{label!r} occurrence {ordinal} was "
                            "given an explicit LegalAddress ordinal; source "
                            "structure remains intact"
                        ),
                    )
                )
            if address is not None and address in by_address:
                findings.append(
                    _finding(
                        "DOC.STRUCTURE.ADDRESS_DUPLICATE",
                        "error",
                        work_id,
                        language,
                        address=address,
                        detail="two addressed source nodes share one address path",
                    )
                )

        if addressed or e_id is not None:
            record = _NodeRecord(
                e_id=e_id,
                kind=kind,
                label=label,
                address=address,
                kind_path=next_kind_path,
                parent_address=parent_address,
                order=(len(address_order) - 1 if addressed else -1),
            )
            records.append(record)
            if e_id is not None:
                previous = by_e_id.get(e_id)
                if previous is not None:
                    findings.append(
                        _finding(
                            "DOC.SOURCE.EID_DUPLICATE",
                            "warning",
                            work_id,
                            language,
                            e_id=e_id,
                            address=address,
                            detail=(
                                "eId is reused; first occurrence was at "
                                f"{previous.address or '<unaddressed>'}"
                            ),
                        )
                    )
                else:
                    by_e_id[e_id] = record
            if address is not None and address not in by_address:
                by_address[address] = record

        next_prefix = address if address is not None else prefix
        next_parent_address = address if addressed else parent_address
        for child in node.children:
            visit(
                child,
                prefix=next_prefix,
                kind_path=next_kind_path,
                parent_address=next_parent_address,
            )

    visit(root, prefix="", kind_path=(), parent_address=None)
    return _TreeIndex(
        node_count=node_count,
        addressed_count=addressed_count,
        records=tuple(records),
        by_e_id=by_e_id,
        by_address=by_address,
        address_order=tuple(address_order),
        source_eid_present=source_eid_present,
        source_eid_absent=source_eid_absent,
    )


def _compare_languages(
    work_id: str,
    left_language: str,
    right_language: str,
    left: _TreeIndex,
    right: _TreeIndex,
    findings: list[DocumentInvariantFinding],
) -> None:
    left_addresses = set(left.by_address)
    right_addresses = set(right.by_address)
    for address in sorted(left_addresses - right_addresses):
        record = left.by_address[address]
        findings.append(
            _finding(
                "DOC.LANGUAGE.ADDRESS_MISSING",
                "warning",
                work_id,
                right_language,
                other_language=left_language,
                e_id=record.e_id,
                address=address,
                detail=(
                    f"canonical address exists in {left_language} but not in "
                    f"{right_language}; source eId is evidence only"
                ),
            )
        )
    for address in sorted(right_addresses - left_addresses):
        record = right.by_address[address]
        findings.append(
            _finding(
                "DOC.LANGUAGE.ADDRESS_EXTRA",
                "warning",
                work_id,
                right_language,
                other_language=left_language,
                e_id=record.e_id,
                address=address,
                detail=(
                    f"canonical address exists in {right_language} but not in "
                    f"{left_language}; source eId is evidence only"
                ),
            )
        )

    common_addresses = sorted(left_addresses & right_addresses)
    for address in common_addresses:
        left_record = left.by_address[address]
        right_record = right.by_address[address]
        if left_record.kind != right_record.kind:
            findings.append(
                _finding(
                    "DOC.IDENTITY.KIND_MISMATCH",
                    "error",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=left_record.e_id,
                    address=left_record.address,
                    detail=(
                        f"kind {left_record.kind!r} vs {right_record.kind!r}"
                    ),
                )
            )
        if left_record.parent_address != right_record.parent_address:
            severity: InvariantSeverity = (
                "error"
                if left_record.parent_address is not None
                and right_record.parent_address is not None
                else "warning"
            )
            findings.append(
                _finding(
                    "DOC.CROSS_EXPRESSION.PARENT_MISMATCH",
                    severity,
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=left_record.e_id,
                    address=left_record.address,
                    detail=(
                        f"canonical parent {left_record.parent_address!r} "
                        f"vs {right_record.parent_address!r}"
                    ),
                )
            )
        if left_record.kind_path != right_record.kind_path:
            findings.append(
                _finding(
                    "DOC.CROSS_EXPRESSION.KIND_PATH_VARIANCE",
                    "warning",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=left_record.e_id,
                    address=left_record.address,
                    detail=(
                        f"kind path {left_record.kind_path!r} vs "
                        f"{right_record.kind_path!r}"
                    ),
                )
            )
        if left_record.e_id != right_record.e_id:
            findings.append(
                _finding(
                    "DOC.SOURCE.CROSS_LANGUAGE_EID_NONCORRESPONDENCE",
                    "observation",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=left_record.e_id or right_record.e_id,
                    address=left_record.address,
                    detail=(
                        f"source eId {left_record.e_id!r} vs "
                        f"{right_record.e_id!r}; canonical address remains "
                        "the semantic comparison key"
                    ),
                )
            )

    left_order = tuple(address for address in left.address_order if address in right_addresses)
    right_order = tuple(address for address in right.address_order if address in left_addresses)
    if left_order != right_order:
        first_difference = next(
            (
                (index, left_e_id, right_e_id)
                for index, (left_e_id, right_e_id) in enumerate(
                    zip(left_order, right_order, strict=False)
                )
                if left_e_id != right_e_id
            ),
            (min(len(left_order), len(right_order)), "<end>", "<end>"),
        )
        findings.append(
            _finding(
                "DOC.CROSS_EXPRESSION.ORDER_VARIANCE",
                "warning",
                work_id,
                left_language,
                other_language=right_language,
                detail=(
                    f"common canonical-address order diverges at index "
                    f"{first_difference[0]}: {first_difference[1]!r} vs "
                    f"{first_difference[2]!r}"
                ),
            )
        )


def _compare_raw_num_labels(
    work_id: str,
    left_language: str,
    right_language: str,
    left: Mapping[str, str],
    right: Mapping[str, str],
    findings: list[DocumentInvariantFinding],
) -> None:
    """Record source spelling differences without using them as coordinates."""

    for e_id in sorted(set(left) & set(right)):
        if left[e_id] == right[e_id]:
            continue
        findings.append(
            _finding(
                "DOC.SOURCE.RAW_NUM_VARIANCE",
                "observation",
                work_id,
                left_language,
                other_language=right_language,
                e_id=e_id,
                detail=(
                    f"source <num> text {left[e_id]!r} vs {right[e_id]!r}; "
                    "language-local presentation is not legal identity"
                ),
            )
        )


def _compare_flat_rows(
    work_id: str,
    language: str,
    index: _TreeIndex,
    rows: Sequence[FlatDocumentRow],
    findings: list[DocumentInvariantFinding],
) -> None:
    seen_addresses: dict[str, int] = {}
    seen_e_ids: dict[str, int] = {}
    actual_addresses: list[str] = []
    expected_addresses = tuple(index.by_address)

    for row_index, row in enumerate(rows):
        actual_addresses.append(row.address)
        previous_address = seen_addresses.get(row.address)
        if previous_address is not None:
            findings.append(
                _finding(
                    "DOC.FLAT.ADDRESS_DUPLICATE",
                    "error",
                    work_id,
                    language,
                    address=row.address,
                    detail=f"flat row also appeared at index {previous_address}",
                )
            )
        else:
            seen_addresses[row.address] = row_index

        record: _NodeRecord | None
        if row.eId is not None:
            previous_e_id = seen_e_ids.get(row.eId)
            if previous_e_id is not None:
                findings.append(
                    _finding(
                        "DOC.FLAT.EID_DUPLICATE",
                        "error",
                        work_id,
                        language,
                        e_id=row.eId,
                        address=row.address,
                        detail=f"flat eId also appeared at index {previous_e_id}",
                    )
                )
            else:
                seen_e_ids[row.eId] = row_index
        # The canonical address is the semantic key.  A flat row that keeps a
        # source or generated eId must still resolve by address; eId equality
        # is never allowed to rekey a row onto a different legal node.
        record = index.by_address.get(row.address)

        if record is None:
            findings.append(
                _finding(
                    "DOC.FLAT.EXTRA_ROW",
                    "error",
                    work_id,
                    language,
                    e_id=row.eId,
                    address=row.address,
                    detail="flat row has no matching addressed source node",
                )
            )
            continue
        if record.kind != row.kind:
            findings.append(
                _finding(
                    "DOC.FLAT.KIND_MISMATCH",
                    "error",
                    work_id,
                    language,
                    e_id=record.e_id,
                    address=row.address,
                    detail=f"source kind is {record.kind!r}",
                )
            )

    expected_set = set(expected_addresses)
    actual_set = set(actual_addresses)
    for address in sorted(expected_set - actual_set):
        record = index.by_address[address]
        findings.append(
            _finding(
                "DOC.FLAT.MISSING_ROW",
                "error",
                work_id,
                language,
                e_id=record.e_id,
                address=address,
                detail="addressed source node is absent from the flat projection",
            )
        )
    for address in sorted(actual_set - expected_set):
        findings.append(
            _finding(
                "DOC.FLAT.EXTRA_ROW",
                "error",
                work_id,
                language,
                address=address,
                detail="flat projection contains an address absent from the tree",
            )
        )
    if tuple(actual_addresses) != expected_addresses:
        findings.append(
            _finding(
                "DOC.FLAT.ORDER_VARIANCE",
                "warning",
                work_id,
                language,
                detail="flat rows are not in the source tree's preorder",
            )
        )


def _finding(
    code: str,
    severity: InvariantSeverity,
    work_id: str,
    language: str,
    *,
    other_language: str | None = None,
    e_id: str | None = None,
    address: str | None = None,
    detail: str = "",
) -> DocumentInvariantFinding:
    return DocumentInvariantFinding(
        code=code,
        severity=severity,
        work_id=work_id,
        language=language,
        other_language=other_language,
        e_id=e_id,
        address=address,
        detail=detail[:400],
    )


__all__ = [
    "DocumentInvariantFinding",
    "DocumentInvariantReport",
    "InvariantPlane",
    "InvariantSeverity",
    "SourceEidCoverage",
    "audit_document_trees",
]
