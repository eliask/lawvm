"""Qualified appendix-item insertion is a refusal at the ordinary compile boundary."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from lawvm.corpus_store import CorpusStore, get_corpus_store
from lawvm.core.compile_result import StrictProfile
from lawvm.core.phase_result import PhaseResult
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.finland.acquisition import build_amendment_acquisition_result
from lawvm.finland.archive_store import statute_url
from lawvm.finland.corpus_paths import finlex_archive_path
from lawvm.finland.frontend_compile import normalize_and_compile_ops
from lawvm.finland.johtolause.api import ClauseParseResult, parse_clause
from lawvm.finland.ops import AmendmentOp
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.statute import ReplayState
from lawvm.finland.strict_profile import FINLAND_INGESTION_V1
from lawvm.xml_ingest import xml_to_ir_node


@pytest.fixture(scope="module")
def finlex() -> Iterator[CorpusStore]:
    path = Path(finlex_archive_path())
    if not path.is_file():
        pytest.skip("Finlex archive required for appendix insertion compile controls")
    store = get_corpus_store(readonly=True)
    try:
        yield store
    finally:
        store.close()


def _acquire_and_compile(
    store: CorpusStore, amendment: str, parent: str, profile: StrictProfile | None = None
) -> tuple[ClauseParseResult, PhaseResult[list[AmendmentOp]]]:
    source_xml = store.read_source(amendment)
    base_xml = store.read_source(parent)
    assert source_xml is not None and base_xml is not None
    tree = parse_corpus_xml(source_xml)
    base_tree = parse_corpus_xml(base_xml)
    base_body = base_tree.find(".//{*}body")
    assert base_body is not None
    base = xml_to_ir_node(base_body)
    model = AmendmentSourceModel.from_tree(tree, source_ref=statute_url(amendment), source_bytes=source_xml)
    title = model.title()
    acquisition = build_amendment_acquisition_result(
        xml_bytes=source_xml,
        muutos_tree=tree,
        parent_id=parent,
        amendment_id=amendment,
        source_title=title,
        parent_title=AmendmentSourceModel.from_tree(base_tree).title(),
        strict_profile=profile,
    )
    decision = acquisition.decision
    assert decision.should_apply and decision.selected_lane == "preamble"
    parsed = parse_clause(decision.chosen_operative_text, statute_id=amendment)
    compiled = normalize_and_compile_ops(
        decision.chosen_normalized_text,
        tree,
        ReplayState(ir=base),
        amendment,
        title,
        used_preamble_body_fallback=False,
        parent_id=parent,
        strict_profile=profile,
        base_ir=base,
        source_model=model,
    )
    return parsed, compiled


def test_qualified_insertion_binds_the_appendix_not_the_preceding_section() -> None:
    result = parse_clause(
        "muutetaan 4 §:n 1 momentti sekä lisätään liitteeseen 3, "
        "sellaisena kuin se on laissa 100/2020, uusi 5 a ja 6 kohta seuraavasti:"
    )

    assert result.parsed_ops == []
    decline = result.grammar_decline_evidence
    assert decline is not None
    assert decline.token_category == "LIITE"
    assert [(arm.appendix_label, arm.item_labels) for arm in decline.appendix_item_insertions] == [
        ("3", ("5 a", "6")),
    ]
    assert [(binding.target_labels, binding.cited_statute_id) for binding in result.target_version_bindings] == [
        (("3",), "2020/100"),
    ]


@pytest.mark.parametrize("verb", ["muutetaan", "kumotaan"])
def test_qualified_appendix_shape_without_insertion_verb_has_no_insertion_refusal(verb: str) -> None:
    result = parse_clause(
        f"{verb} liitteeseen 3, sellaisena kuin se on laissa 100/2020, uusi 5 a kohta seuraavasti:"
    )
    decline = result.grammar_decline_evidence
    assert decline is None or decline.appendix_item_insertions == ()


@pytest.mark.parametrize("profile", [None, FINLAND_INGESTION_V1], ids=["ordinary", "strict"])
@pytest.mark.parametrize(
    ("amendment", "parent", "appendix", "cited", "item"),
    [("2015/1308", "2006/1022", "3", "2010/868", "5 a"), ("2026/785", "2025/124", "I", "2025/997", "16")],
)
def test_archived_appendix_item_refuses_all_compiled_operations(
    finlex: CorpusStore, amendment: str, parent: str, appendix: str, cited: str, item: str, profile: StrictProfile | None
) -> None:
    parsed, compiled = _acquire_and_compile(finlex, amendment, parent, profile)

    # The ordinary path for 2026/785 used to emit a fallback REPLACE of 26 §.
    assert compiled.output == []
    assert parsed.parsed_ops == []
    assert [
        binding.target_labels for binding in parsed.target_version_bindings
        if binding.cited_statute_id == cited and binding.witness is not None
    ][-1:] == [(appendix,)]
    decline = parsed.grammar_decline_evidence
    assert decline is not None and decline.source_span is not None
    assert [(arm.appendix_label, arm.item_labels) for arm in decline.appendix_item_insertions] == [(appendix, (item,))]
    assert any(
        finding.blocking and finding.kind == "PARSE.FRONTEND_BLOCKING_DIAGNOSTIC"
        and finding.detail["rule_id"] == "fi.johtolause.appendix_item_insertion_refusal.v1"
        and f"appendix {appendix}, item(s) {item}" in str(finding.detail["message"])
        for finding in compiled.finding_ledger
    )


@pytest.mark.parametrize(
    ("amendment", "parent", "appendix_op", "operation_count"),
    [
        ("2003/668", "2001/959", "M A ", 1),
        ("1995/881", "1988/161", "K A C", 4),
        ("2026/650", "2014/1130", "M A ", 0),
        ("2000/498", "1998/238", "M A ", 1),
        ("1999/36", "1995/576", "M A ", 0),
        ("2026/478", "2015/783", "M A 4", 5),
    ],
)
def test_archived_modify_and_repeal_keep_conversion_refusals_and_section_operations(
    finlex: CorpusStore, amendment: str, parent: str, appendix_op: str, operation_count: int
) -> None:
    parsed, compiled = _acquire_and_compile(finlex, amendment, parent)

    assert parsed.grammar_decline_evidence is None
    assert appendix_op in [op.raw for op in parsed.parsed_ops]
    assert len(compiled.output) == operation_count
    assert any(
        finding.blocking and finding.kind == "ELAB.STRICT_REJECTED_OPERATION"
        and "unsupported Finland top-level" in str(finding.detail["message"])
        for finding in compiled.finding_ledger
    )
    if amendment == "2026/478":
        assert [b.target_labels for b in parsed.target_version_bindings if b.cited_statute_id == "2022/1142"] == [("5",)]


def test_archived_incomplete_appendix_tax_table_clause_still_refuses_compilation(finlex: CorpusStore) -> None:
    parsed, compiled = _acquire_and_compile(finlex, "2015/378", "1994/1472")

    assert compiled.output == []
    decline = parsed.grammar_decline_evidence
    assert decline is not None and decline.appendix_item_insertions == ()
    assert any(finding.blocking and finding.kind == "PARSE.FRONTEND_BLOCKING_DIAGNOSTIC"
               for finding in compiled.finding_ledger)
