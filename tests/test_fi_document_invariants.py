"""Synthetic and opt-in corpus tests for multilingual document invariants."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lawvm.api.document_invariants import audit_document_trees
from lawvm.api.domain import FlatDocumentRow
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


def test_language_local_part_spelling_is_observation_not_identity_failure() -> None:
    report = audit_document_trees(
        "synthetic/1",
        {"fi": _tree(part_label="3", section_label="1"), "sv": _tree(part_label="3kap.", section_label="1.")},
        flat_rows={"fi": _flat(part_label="3", section_label="1"), "sv": _flat(part_label="3kap.", section_label="1.")},
        raw_num_labels={
            "fi": {"part_3": "3 luku"},
            "sv": {"part_3": "3 Kap."},
        },
    )

    assert report.error_count == 0
    assert report.checked_language_pairs == 1
    codes = {finding.code for finding in report.findings}
    assert "DOC.PRESENTATION.LABEL_VARIANCE" in codes
    assert "DOC.PRESENTATION.ADDRESS_VARIANCE" in codes
    assert "DOC.PRESENTATION.RAW_NUM_VARIANCE" in codes
    assert "DOC.FLAT.MISSING_ROW" not in codes


def test_common_eid_kind_and_parent_are_load_bearing() -> None:
    fi = _tree(part_label="3", section_label="1")
    sv = _tree(part_label="3", section_label="1", section_kind=IRNodeKind.SUBSECTION)
    report = audit_document_trees("synthetic/2", {"fi": fi, "sv": sv})

    assert report.error_count >= 1
    assert any(
        finding.code == "DOC.IDENTITY.KIND_MISMATCH" for finding in report.findings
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


@pytest.mark.slow
@pytest.mark.skipif(
    not Path("data/finlex.farchive").exists(),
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
