"""Synthetic and opt-in corpus tests for multilingual document invariants."""

import os

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.api.document_invariants import audit_document_trees
from lawvm.api.domain import FlatDocumentRow
from lawvm.api.service import _flat_rows
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.fi_document_invariant_audit import audit_fi_corpus

def _tree(*, part_label: str, section_label: str, section_kind: IRNodeKind = IRNodeKind.SECTION) -> IRNode:
    section = IRNode(
        kind=section_kind,
        label=section_label,
        attrs={"eId": "sec_1"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="language-local text"),),
    )
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.PART,
                label=part_label,
                attrs={"eId": "part_3"},
                children=(section,),
            ),
        ),
    )


def _flat(*, part_label: str, section_label: str) -> tuple[FlatDocumentRow, ...]:
    return (
        FlatDocumentRow(
            address=f"part:{part_label}",
            kind="part",
            label=part_label,
            num=part_label,
            heading="",
            eId="part_3",
        ),
        FlatDocumentRow(
            address=f"part:{part_label}/section:{section_label}",
            kind="section",
            label=section_label,
            num=section_label,
            heading="",
            eId="sec_1",
            content="language-local text",
        ),
    )


def test_language_local_source_number_spelling_does_not_change_semantic_address() -> None:
    report = audit_document_trees(
        "synthetic/1",
        {"fi": _tree(part_label="3", section_label="1"), "sv": _tree(part_label="3", section_label="1")},
        flat_rows={"fi": _flat(part_label="3", section_label="1"), "sv": _flat(part_label="3", section_label="1")},
        raw_num_labels={
            "fi": {"part_3": "3 luku"},
            "sv": {"part_3": "3 Kap."},
        },
    )

    assert report.error_count == 0
    assert report.checked_language_pairs == 1
    codes = {finding.code for finding in report.findings}
    assert "DOC.SOURCE.RAW_NUM_VARIANCE" in codes
    assert "DOC.LANGUAGE.ADDRESS_MISSING" not in codes
    assert "DOC.LANGUAGE.ADDRESS_EXTRA" not in codes
    assert "DOC.FLAT.MISSING_ROW" not in codes
    assert report.source_eid_coverage[0].present == 2
    assert report.source_eid_coverage[0].absent == 0


def test_canonical_address_difference_is_a_cross_expression_residual() -> None:
    fi = _tree(part_label="3", section_label="1")
    sv = _tree(part_label="3", section_label="1", section_kind=IRNodeKind.SUBSECTION)
    report = audit_document_trees("synthetic/2", {"fi": fi, "sv": sv})

    assert report.error_count == 0
    assert any(finding.code == "DOC.LANGUAGE.ADDRESS_MISSING" for finding in report.findings)
    assert any(finding.code == "DOC.LANGUAGE.ADDRESS_EXTRA" for finding in report.findings)


def test_source_eid_changes_do_not_rekey_semantic_nodes() -> None:
    fi = _tree(part_label="3", section_label="1")
    sv = _tree(part_label="3", section_label="1")
    sv = IRNode(
        kind=sv.kind,
        children=(
            IRNode(
                kind=sv.children[0].kind,
                label=sv.children[0].label,
                attrs={"eId": "publisher-part"},
                children=(
                    IRNode(
                        kind=sv.children[0].children[0].kind,
                        label=sv.children[0].children[0].label,
                        attrs={"eId": "publisher-section"},
                        children=sv.children[0].children[0].children,
                    ),
                ),
            ),
        ),
    )
    report = audit_document_trees("synthetic/2b", {"fi": fi, "sv": sv})

    assert report.error_count == 0
    assert any(
        finding.code == "DOC.SOURCE.CROSS_LANGUAGE_EID_NONCORRESPONDENCE"
        for finding in report.findings
    )


def test_flat_projection_cannot_drop_or_rekey_a_source_node() -> None:
    report = audit_document_trees(
        "synthetic/3",
        {"fi": _tree(part_label="3", section_label="1")},
        flat_rows={
            "fi": (
                FlatDocumentRow(
                    address="part:3",
                    kind="part",
                    label="3",
                    num="3",
                    heading="",
                    eId="part_3",
                ),
            )
        },
    )

    assert any(
        finding.code == "DOC.FLAT.MISSING_ROW" for finding in report.findings
    )
    assert report.error_count >= 1


def test_duplicate_source_labels_get_explicit_document_ordinals() -> None:
    duplicate = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        attrs={"eId": "sec_8_a"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="first"),),
    )
    second = IRNode(
        kind=IRNodeKind.SECTION,
        label="8",
        attrs={"eId": "sec_8_b"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text="second"),),
    )
    tree = IRNode(kind=IRNodeKind.BODY, children=(duplicate, second))
    rows = tuple(_flat_rows(tree))

    assert [row.address for row in rows] == [
        "section:8",
        "section:8[ordinals:0=2]",
    ]
    report = audit_document_trees("synthetic/duplicate", {"fi": tree}, flat_rows={"fi": rows})
    assert report.error_count == 0
    assert any(
        finding.code == "DOC.SOURCE.DUPLICATE_LABEL_ORDINALIZED"
        for finding in report.findings
    )


@pytest.mark.slow
@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping Finlex document corpus audit",
)
def test_finlex_document_invariants_stream_over_real_corpus() -> None:
    """Exercise the real source reader without treating findings as repairs.

    The default slow run checks a bounded operational slice.  Set
    ``LAWVM_DOCUMENT_INVARIANT_LIMIT=0`` for the complete 59k-ID source sweep;
    the standalone script defaults to that full sweep as well.
    """

    limit = int(os.environ.get("LAWVM_DOCUMENT_INVARIANT_LIMIT", "1000"))
    reports = 0

    def collect(_report) -> None:
        nonlocal reports
        reports += 1

    summary = audit_fi_corpus(
        limit=limit,
        on_report=collect,
        example_limit=0,
    )
    assert reports == summary.statutes_checked
    assert summary.statutes_checked == summary.statutes_requested
    assert all(code.startswith("DOC.") for code, _count in summary.finding_counts)
    assert sum(count for _severity, count in summary.severity_counts) == sum(
        count for _code, count in summary.finding_counts
    )
