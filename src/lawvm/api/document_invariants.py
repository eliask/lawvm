"""Multilingual document and projection invariants.

This module audits the *identity and shape* of source-document trees without
pretending that two language editions have the same prose or presentation.
Finlex is a useful example: a Swedish source may expose ``part:3kap.`` while
the Finnish source exposes ``part:3``.  Those labels are observations.  The
language-neutral ``eId``, node kind, nearest identified parent, and relative
document order are the comparison waist.

The auditor is deliberately non-mutating and never chooses a winning tree.
Every disagreement is a typed finding.  It is suitable for a streaming corpus
runner: one :class:`DocumentInvariantReport` can be emitted and discarded
before the next statute is parsed, so a large archive does not become a cache
of all parsed source roots.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Literal, Mapping, Sequence

from lawvm.api.domain import FlatDocumentRow
from lawvm.core.ir import IRNode

InvariantSeverity = Literal["error", "warning", "observation"]

# These are presentation/text leaves rather than legal coordinates.  This is
# intentionally a local projection rule, mirroring the document API's tree
# projection, not a semantic change to IR replay.
_NON_COORDINATE_KINDS: frozenset[str] = frozenset(
    {
        "content",
        "formula",
        "heading",
        "num",
        "intro",
        "wrapUp",
        "preface",
        "preamble",
        "signature",
        "person",
        "ref",
        "i",
        "crossheading",
    }
)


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

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "work_id": self.work_id,
            "language": self.language,
            "other_language": self.other_language,
            "eId": self.e_id,
            "address": self.address,
            "detail": self.detail,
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
    parent_e_id: str | None
    order: int


@dataclass(frozen=True, slots=True)
class _TreeIndex:
    node_count: int
    addressed_count: int
    records: tuple[_NodeRecord, ...]
    by_e_id: Mapping[str, _NodeRecord]
    by_address: Mapping[str, _NodeRecord]
    e_id_order: tuple[str, ...]


def audit_document_trees(
    work_id: str,
    trees: Mapping[str, IRNode],
    *,
    flat_rows: Mapping[str, Sequence[FlatDocumentRow]] | None = None,
    raw_num_labels: Mapping[str, Mapping[str, str]] | None = None,
) -> DocumentInvariantReport:
    """Audit one or more language trees and optional flat projections.

    The function compares only facts owned by the parsed tree: eId identity,
    structural kind, identified ancestry, and order.  Labels, addresses,
    headings, and text may differ by language and are emitted as observations
    when they do.  No input tree or row is modified.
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
    e_id_order: list[str] = []
    node_count = 0
    addressed_count = 0

    def visit(
        node: IRNode,
        *,
        prefix: str,
        kind_path: tuple[str, ...],
        parent_e_id: str | None,
    ) -> None:
        nonlocal addressed_count, node_count
        node_count += 1
        kind = str(node.kind)
        label = node.label
        addressed = bool(label) and kind not in _NON_COORDINATE_KINDS
        address = f"{prefix}/{kind}:{label}" if prefix and addressed else (
            f"{kind}:{label}" if addressed else None
        )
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
                    "DOC.IDENTITY.EID_INVALID",
                    "error",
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
                findings.append(
                    _finding(
                        "DOC.IDENTITY.EID_MISSING",
                        "warning",
                        work_id,
                        language,
                        address=address,
                        detail="addressed source node has no language-neutral eId",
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
                parent_e_id=parent_e_id,
                order=len(e_id_order),
            )
            records.append(record)
            if e_id is not None:
                e_id_order.append(e_id)
                previous = by_e_id.get(e_id)
                if previous is not None:
                    findings.append(
                        _finding(
                            "DOC.IDENTITY.EID_DUPLICATE",
                            "error",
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
        next_parent_e_id = e_id if e_id is not None else parent_e_id
        for child in node.children:
            visit(
                child,
                prefix=next_prefix,
                kind_path=next_kind_path,
                parent_e_id=next_parent_e_id,
            )

    visit(root, prefix="", kind_path=(), parent_e_id=None)
    return _TreeIndex(
        node_count=node_count,
        addressed_count=addressed_count,
        records=tuple(records),
        by_e_id=by_e_id,
        by_address=by_address,
        e_id_order=tuple(e_id_order),
    )


def _compare_languages(
    work_id: str,
    left_language: str,
    right_language: str,
    left: _TreeIndex,
    right: _TreeIndex,
    findings: list[DocumentInvariantFinding],
) -> None:
    left_ids = set(left.by_e_id)
    right_ids = set(right.by_e_id)
    for e_id in sorted(left_ids - right_ids):
        findings.append(
            _finding(
                "DOC.LANGUAGE.EID_MISSING",
                "warning",
                work_id,
                right_language,
                other_language=left_language,
                e_id=e_id,
                address=left.by_e_id[e_id].address,
                detail=f"eId exists in {left_language} but not in {right_language}",
            )
        )
    for e_id in sorted(right_ids - left_ids):
        findings.append(
            _finding(
                "DOC.LANGUAGE.EID_EXTRA",
                "warning",
                work_id,
                right_language,
                other_language=left_language,
                e_id=e_id,
                address=right.by_e_id[e_id].address,
                detail=f"eId exists in {right_language} but not in {left_language}",
            )
        )

    common_ids = sorted(left_ids & right_ids)
    for e_id in common_ids:
        left_record = left.by_e_id[e_id]
        right_record = right.by_e_id[e_id]
        if left_record.kind != right_record.kind:
            findings.append(
                _finding(
                    "DOC.IDENTITY.KIND_MISMATCH",
                    "error",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=e_id,
                    address=left_record.address,
                    detail=(
                        f"kind {left_record.kind!r} vs {right_record.kind!r}"
                    ),
                )
            )
        if left_record.parent_e_id != right_record.parent_e_id:
            severity: InvariantSeverity = (
                "error"
                if left_record.parent_e_id is not None
                and right_record.parent_e_id is not None
                else "warning"
            )
            findings.append(
                _finding(
                    "DOC.STRUCTURE.PARENT_MISMATCH",
                    severity,
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=e_id,
                    address=left_record.address,
                    detail=(
                        f"nearest identified parent {left_record.parent_e_id!r} "
                        f"vs {right_record.parent_e_id!r}"
                    ),
                )
            )
        if left_record.kind_path != right_record.kind_path:
            findings.append(
                _finding(
                    "DOC.STRUCTURE.KIND_PATH_VARIANCE",
                    "warning",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=e_id,
                    address=left_record.address,
                    detail=(
                        f"kind path {left_record.kind_path!r} vs "
                        f"{right_record.kind_path!r}"
                    ),
                )
            )
        if left_record.label != right_record.label:
            findings.append(
                _finding(
                    "DOC.PRESENTATION.LABEL_VARIANCE",
                    "observation",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=e_id,
                    address=left_record.address,
                    detail=(
                        f"language-local labels {left_record.label!r} vs "
                        f"{right_record.label!r}; eId remains the identity"
                    ),
                )
            )
        if left_record.address != right_record.address:
            findings.append(
                _finding(
                    "DOC.PRESENTATION.ADDRESS_VARIANCE",
                    "observation",
                    work_id,
                    left_language,
                    other_language=right_language,
                    e_id=e_id,
                    address=left_record.address,
                    detail=(
                        f"language-local address paths {left_record.address!r} "
                        f"vs {right_record.address!r}"
                    ),
                )
            )

    left_order = tuple(e_id for e_id in left.e_id_order if e_id in right_ids)
    right_order = tuple(e_id for e_id in right.e_id_order if e_id in left_ids)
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
                "DOC.STRUCTURE.ORDER_VARIANCE",
                "warning",
                work_id,
                left_language,
                other_language=right_language,
                detail=(
                    f"common eId order diverges at index {first_difference[0]}: "
                    f"{first_difference[1]!r} vs {first_difference[2]!r}"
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
                "DOC.PRESENTATION.RAW_NUM_VARIANCE",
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
            record = index.by_e_id.get(row.eId)
        else:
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
        if row.eId is None and record.e_id:
            findings.append(
                _finding(
                    "DOC.FLAT.EID_MISSING",
                    "warning",
                    work_id,
                    language,
                    e_id=record.e_id,
                    address=row.address,
                    detail="flat row omitted the source node eId",
                )
            )
        if record.address != row.address:
            findings.append(
                _finding(
                    "DOC.FLAT.ADDRESS_MISMATCH",
                    "error",
                    work_id,
                    language,
                    e_id=record.e_id,
                    address=row.address,
                    detail=f"source address is {record.address!r}",
                )
            )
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
    "InvariantSeverity",
    "audit_document_trees",
]
