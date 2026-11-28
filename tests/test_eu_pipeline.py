"""EU replay pipeline-focused regression tests."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from lawvm.core.temporal import TemporalEvent, TemporalOperationSelector, TemporalScope
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.semantic_types import IRNodeKind
from lawvm.eu.ops_parser import EUOpsParser
from lawvm.eu.pipeline import EUReplayPipeline, EUReplayResult, apply_eu_ops
from lawvm.replay_adjudication import CompileAdjudication

def test_discover_affecting_acts_deduplicates_filters_and_sorts(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def fake_request_notice(notice):
        calls.append(notice.celex)
        xml = """
        <TREE>
          <AMENDED_BY_WORK>
            <URI><IDENTIFIER>32000R0001</IDENTIFIER></URI>
          </AMENDED_BY_WORK>
          <MODIFIED_BY_WORK>
            <URI><VALUE>https://publications.europa.eu/resource/celex/32000R0003?foo=bar</VALUE></URI>
          </MODIFIED_BY_WORK>
          <AMENDED_BY_WORK>
            <URI><IDENTIFIER>32000R0001</IDENTIFIER></URI>
          </AMENDED_BY_WORK>
          <HAS_CORRIGENDUM_WORK>
            <URI><VALUE>https://publications.europa.eu/resource/celex/0BAD</VALUE></URI>
          </HAS_CORRIGENDUM_WORK>
          <WORK_HAS_MODIFICATION>
            <URI><IDENTIFIER>0NOTDIGIT</IDENTIFIER></URI>
          </WORK_HAS_MODIFICATION>
          <CORRECTED_BY>
            <URI><IDENTIFIER>32000R0000</IDENTIFIER></URI>
          </CORRECTED_BY>
          <CORRECTED_BY>
            <URI><IDENTIFIER>AX32000R0009</IDENTIFIER></URI>
          </CORRECTED_BY>
          <WORK_HAS_MODIFICATION>
            <URI><VALUE>https://publications.europa.eu/resource/celex/32000R0002</VALUE></URI>
          </WORK_HAS_MODIFICATION>
        </TREE>
        """
        return xml.encode("utf-8"), {"ok": True}

    monkeypatch.setattr("lawvm.eu.pipeline._request_notice", fake_request_notice)

    pipeline = EUReplayPipeline(cache_dir=tmp_path)
    affecting = pipeline.discover_affecting_acts("32000R0000")

    assert calls == ["32000R0000"]
    assert affecting == ["32000R0001", "32000R0002", "32000R0003"]
    rejection_rows = [
        diagnostic for diagnostic in pipeline.diagnostics if diagnostic.rule_id == "eu_affecting_candidate_celex_rejected"
    ]
    assert [row.exception_type for row in rejection_rows] == [
        "invalid_candidate_celex",
        "invalid_candidate_celex",
        "self_reference_candidate",
        "invalid_candidate_celex",
    ]
    assert [row.detail["reason_code"] for row in rejection_rows] == [
        "invalid_candidate_celex",
        "invalid_candidate_celex",
        "self_reference_candidate",
        "invalid_candidate_celex",
    ]
    assert all(row.strict_disposition == "block" for row in rejection_rows)


def test_discover_affecting_acts_records_acquisition_failure(monkeypatch, tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    def fake_request_notice(notice):
        raise RuntimeError("cellar unavailable")

    monkeypatch.setattr("lawvm.eu.pipeline._request_notice", fake_request_notice)

    affecting = pipeline.discover_affecting_acts("32000R0000")

    assert affecting == []
    assert len(pipeline.diagnostics) == 1
    diagnostic = pipeline.diagnostics[0]
    assert diagnostic.rule_id == "eu_affecting_discovery_failed"
    assert diagnostic.family == "source_pathology"
    assert diagnostic.phase == "acquisition"
    assert diagnostic.celex == "32000R0000"
    assert diagnostic.exception_type == "RuntimeError"
    assert diagnostic.strict_disposition == "block"
    detail = diagnostic.as_detail()
    assert detail["rule_id"] == "eu_affecting_discovery_failed"
    assert detail["family"] == "source_pathology"
    assert detail["blocking"] is True
    assert detail["quirks_disposition"] == "record"


def test_fetch_amendment_text_strips_html_and_entities(monkeypatch, tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    monkeypatch.setattr(
        "lawvm.eu.pipeline._request_notice",
        lambda notice: (b"<tree/>", {"ok": True}),
    )

    def _fake_manifestation_option(
        _notice_path,
        language: str,
        manifestation_type: str,
        **_kwargs,
    ) -> dict[str, object]:
        assert language == "ENG"
        assert manifestation_type == "xhtml"
        return {
            "manifestation_type": "xhtml",
            "items": [{"uri": {"value": "http://example.com/eu.xhtml"}}],
            "manifestation_uri": {"value": "http://example.com/fallback.xhtml"},
        }

    monkeypatch.setattr(
        "lawvm.eu.cellar.select_manifestation_option",
        _fake_manifestation_option,
    )

    html_payload = (
        "<div>Alpha&nbsp;<span>Beta</span> &lsquo;Gamma&rsquo; &rsquo;Delta&rsquo;</div>"
    )

    monkeypatch.setattr(
        "lawvm.eu.cellar._request_url",
        lambda url, accept: (html_payload.encode("utf-8"), {"ok": True}),
    )

    text = pipeline.fetch_amendment_text("32016R0679")

    assert "Alpha" in text
    assert "Beta" in text
    assert "'Gamma'" in text
    assert "'Delta'" in text
    assert "<" not in text and ">" not in text


def test_fetch_amendment_text_records_acquisition_failure(monkeypatch, tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    monkeypatch.setattr(
        "lawvm.eu.pipeline._request_notice",
        lambda notice: (b"<tree/>", {"ok": True}),
    )

    def fail_manifestation(_notice_path, language: str, manifestation_type: str, **_kwargs):
        raise ValueError("no manifestation")

    monkeypatch.setattr(
        "lawvm.eu.cellar.select_manifestation_option",
        fail_manifestation,
    )

    text = pipeline.fetch_amendment_text("32016R0679")

    assert text == ""
    assert [diagnostic.rule_id for diagnostic in pipeline.diagnostics] == ["eu_amendment_text_fetch_failed"]
    assert pipeline.diagnostics[0].exception_type == "ValueError"


def test_compile_ops_records_empty_affecting_act_text(monkeypatch, tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, celex: ["32000R0001"],
    )
    monkeypatch.setattr(
        "lawvm.eu.pipeline._request_notice",
        lambda notice: (b"<tree/>", {}),
    )
    monkeypatch.setattr(
        "lawvm.eu.cellar.select_manifestation_option",
        lambda *args, **kwargs: {
            "manifestation_type": "xhtml",
            "items": [],
            "manifestation_uri": {"value": "https://offline.local/amender.xhtml"},
        },
    )
    monkeypatch.setattr(
        "lawvm.eu.cellar._request_url",
        lambda url, accept: (b"", {}),
    )

    ops = pipeline.compile_ops_for_statute("32000R0000")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in pipeline.diagnostics] == [
        "eu_amendment_text_empty"
    ]
    diagnostic = pipeline.diagnostics[0]
    assert diagnostic.family == "source_pathology"
    assert diagnostic.phase == "acquisition"
    assert diagnostic.celex == "32000R0001"
    assert diagnostic.exception_type == "not_applicable"
    assert diagnostic.strict_disposition == "block"
    assert diagnostic.quirks_disposition == "record"


def test_compile_ops_does_not_duplicate_empty_text_after_fetch_failure(monkeypatch, tmp_path) -> None:
    pipeline = EUReplayPipeline(cache_dir=tmp_path)

    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, celex: ["32000R0001"],
    )

    def fake_fetch_source(self: EUReplayPipeline, celex: str, role: str) -> None:
        self._record_diagnostic(
            rule_id="eu_amendment_text_fetch_failed",
            celex=celex,
            phase="acquisition",
            reason="simulated fetch failure",
            exc=RuntimeError("network down"),
        )
        return None

    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fake_fetch_source)

    ops = pipeline.compile_ops_for_statute("32000R0000")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in pipeline.diagnostics] == [
        "eu_amendment_text_fetch_failed"
    ]


def _baseline_statute() -> IRStatute:
    return IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Section 1"),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Section 2"),),
        ),
    )


def _duplicate_text_statute() -> IRStatute:
    shared_text = " ".join(["same", "text"] * 45)
    return IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=shared_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text=shared_text),),
        ),
    )


def test_eu_ops_parser_preserves_mixed_corrigendum_and_ordinary_amendment_lanes() -> None:
    ops = EUOpsParser().extract_ops(
        "In Article 1, for: old text read: new text; Article 2 is replaced."
    )

    assert [(op.op_id, op.sequence, op.action.value, str(op.target)) for op in ops] == [
        ("corrigenda-1", 1, "replace", "article:1"),
        ("eu-compat-2-1", 2, "replace", "article:2"),
    ]


def test_eu_ops_parser_does_not_duplicate_corrigendum_only_text() -> None:
    parser = EUOpsParser()
    ops = parser.extract_ops("In Article 1, for: old text read: new text.")

    assert [(op.op_id, op.sequence, op.action.value, str(op.target)) for op in ops] == [
        ("corrigenda-1", 1, "replace", "article:1"),
    ]
    assert parser.diagnostics == []


def test_eu_ops_parser_records_unparsed_operative_segment() -> None:
    parser = EUOpsParser()

    ops = parser.extract_ops("The first sentence is replaced by the following text.")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in parser.diagnostics] == ["eu_ops_parser_segment_unparsed"]
    assert parser.diagnostics[0].family == "extraction_gap"
    assert parser.diagnostics[0].phase == "extraction"
    assert parser.diagnostics[0].as_detail()["strict_disposition"] == "record"


def test_eu_ops_parser_records_targetless_corrigendum_formula() -> None:
    parser = EUOpsParser()

    ops = parser.extract_ops("For: old text read: new text.")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in parser.diagnostics] == [
        "eu_ops_parser_corrigendum_target_missing"
    ]


def test_eu_ops_parser_records_unsupported_action_segment() -> None:
    parser = EUOpsParser()

    ops = parser.extract_ops("Article 4 is renumbered as Article 5.")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in parser.diagnostics] == [
        "eu_ops_parser_unsupported_action_segment"
    ]
    assert parser.diagnostics[0].family == "unsupported_action"
    assert parser.diagnostics[0].phase == "extraction"
    assert parser.diagnostics[0].blocking is True
    assert parser.diagnostics[0].as_detail() == {
        "rule_id": "eu_ops_parser_unsupported_action_segment",
        "phase": "extraction",
        "blocking": True,
        "strict_disposition": "block",
        "quirks_disposition": "record",
        "family": "unsupported_action",
        "reason": (
            "EU parser saw an operative-looking amendment segment with an unsupported "
            "action verb: renumber"
        ),
        "source_excerpt": "Article 4 is renumbered as Article 5.",
    }


def test_eu_ops_parser_records_unknown_operative_segment_with_target() -> None:
    parser = EUOpsParser()

    ops = parser.extract_ops("Article 4 is modified as follows.")

    assert ops == []
    assert [diagnostic.rule_id for diagnostic in parser.diagnostics] == [
        "eu_ops_parser_unknown_operative_segment"
    ]
    assert parser.diagnostics[0].family == "unsupported_action"
    assert parser.diagnostics[0].phase == "extraction"
    assert parser.diagnostics[0].blocking is True
    assert parser.diagnostics[0].as_detail()["strict_disposition"] == "block"


def test_eu_ops_parser_does_not_record_unknown_operative_without_target() -> None:
    parser = EUOpsParser()

    ops = parser.extract_ops("The regulation is modified as follows.")

    assert ops == []
    assert parser.diagnostics == []


def test_apply_eu_ops_records_payload_and_target_missing_adjudications(capsys) -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="replace-no-payload",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=None,
            source=OperationSource(statute_id="2026/1"),
        ),
        LegalOperation(
            op_id="replace-article-not-found",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("article", "9"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="9", text="replacement"),
            source=OperationSource(statute_id="2026/2"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert [a.kind for a in adjudications] == [
        "eu_replay_text_payload_missing",
        "eu_replay_target_not_found",
    ]
    assert adjudications[0].op_id == "replace-no-payload"
    assert adjudications[0].detail["rule_id"] == "eu_replay_text_payload_missing"
    assert adjudications[0].detail["phase"] == "replay"
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"
    assert adjudications[1].detail["target"] == "section:9"
    assert adjudications[1].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[1].detail["blocking"] is True
    assert adjudications[1].detail["strict_disposition"] == "block"
    assert adjudications[1].detail["quirks_disposition"] == "record"
    assert adjudications[1].source_statute == "2026/2"
    assert replayed.metadata["eu_replay_applied_op_count"] == 0
    assert replayed.metadata["eu_replay_skipped_op_count"] == 2
    assert capsys.readouterr().out == ""


def test_apply_eu_ops_records_insert_parent_not_found() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="insert-parent-missing",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "99"), ("paragraph", "1"))),
            payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="inserted"),
            source=OperationSource(statute_id="2026/3"),
        ),
    ]

    apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert len(adjudications) == 1
    assert adjudications[0].kind == "eu_replay_parent_not_found"
    assert adjudications[0].detail["parent_kind"] == "section"
    assert adjudications[0].detail["parent_label"] == "99"
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_apply_eu_ops_inserts_under_exact_scoped_parent() -> None:
    baseline = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="chapter 1 article 1"),),
                ),
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="2",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="chapter 2 article 1"),),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="insert-scoped-point",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "2"), ("article", "1"), ("point", "9"))),
            payload=IRNode(kind=IRNodeKind.ITEM, label="9", text="inserted"),
            source=OperationSource(statute_id="2026/3"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert adjudications == []
    chapter_1_section = replayed.body.children[0].children[0]
    chapter_2_section = replayed.body.children[1].children[0]
    assert chapter_1_section.children == ()
    assert chapter_2_section.children == (IRNode(kind=IRNodeKind.ITEM, label="9", text="inserted"),)


def test_apply_eu_ops_inserts_under_article_wrapped_by_division() -> None:
    """Real 32010R1093/32013R1022 shape: Article 8 is wrapped in an unnamed
    DIVISION that the amendment address does not name."""
    baseline = IRStatute(
        statute_id="32010R1093",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.DIVISION,
                    label="",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="article 8"),),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="32013R1022-1.11",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("article", "8"), ("paragraph", ""))),
            payload=IRNode(kind=IRNodeKind.PARAGRAPH, label="1a", text="inserted"),
            source=OperationSource(statute_id="32013R1022"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert adjudications == []
    article_8 = replayed.body.children[0].children[0]
    assert article_8.children == (
        IRNode(kind=IRNodeKind.PARAGRAPH, label="1a", text="inserted"),
    )


def test_apply_eu_ops_inserts_under_nested_parent_wrapped_by_division() -> None:
    """Real 32010R1093/32013R1022 shape: Article 29 paragraph 2 exists under
    an unnamed DIVISION prefix, so exact body-root resolution is too strict."""
    baseline = IRStatute(
        statute_id="32010R1093",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.DIVISION,
                    label="",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="29",
                            children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),),
                        ),
                    ),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="32013R1022-1.24",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(
                path=(("article", "29"), ("paragraph", "2"), ("subparagraph", ""))
            ),
            payload=IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2a", text="inserted"),
            source=OperationSource(statute_id="32013R1022"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert adjudications == []
    paragraph_2 = replayed.body.children[0].children[0].children[0]
    assert paragraph_2.children == (
        IRNode(kind=IRNodeKind.SUBPARAGRAPH, label="2a", text="inserted"),
    )


def test_apply_eu_ops_blocks_unscoped_parent_hijack() -> None:
    baseline = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="chapter 1 article 1"),),
                ),
            ),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="insert-missing-scope",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("chapter", "2"), ("article", "1"), ("point", "9"))),
            payload=IRNode(kind=IRNodeKind.ITEM, label="9", text="inserted"),
            source=OperationSource(statute_id="2026/3"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert replayed.body == baseline.body
    assert replayed.metadata["eu_replay_applied_op_count"] == 0
    assert replayed.metadata["eu_replay_skipped_op_count"] == 1
    assert len(adjudications) == 1
    assert adjudications[0].kind == "eu_replay_insert_parent_scope_unresolved"
    assert adjudications[0].detail["rule_id"] == "eu_replay_insert_parent_scope_unresolved"
    assert adjudications[0].detail["parent_path"] == ("chapter:2", "section:1")
    assert adjudications[0].detail["unscoped_parent_candidates"] == (("chapter:1", "section:1"),)
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_apply_eu_ops_records_unsupported_and_unknown_action() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="unsupported-renumber",
            sequence=1,
            action=StructuralAction.RENUMBER,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="new"),
            source=OperationSource(statute_id="2026/4"),
        ),
    ]

    apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert [a.kind for a in adjudications] == [
        "eu_replay_unsupported_action",
    ]
    assert adjudications[0].op_id == "unsupported-renumber"
    assert adjudications[0].detail["action"] == "renumber"
    assert adjudications[0].detail["rule_id"] == "eu_replay_unsupported_action"
    assert adjudications[0].detail["phase"] == "replay"
    assert adjudications[0].detail["family"] == "unsupported_or_unresolved_action"
    assert adjudications[0].detail["blocking"] is True
    assert adjudications[0].detail["strict_disposition"] == "block"
    assert adjudications[0].detail["quirks_disposition"] == "record"


def test_apply_eu_ops_records_tree_invariant_violation_after_successful_insert() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="insert-duplicate-section",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("section", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="duplicate"),
            source=OperationSource(statute_id="2026/10"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert len(replayed.body.children) == 3
    invariant_adjudications = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "eu_replay_tree_invariant_violation"
    ]
    assert len(invariant_adjudications) == 1
    assert invariant_adjudications[0].op_id == "insert-duplicate-section"
    assert invariant_adjudications[0].detail["action"] == "insert"
    assert invariant_adjudications[0].detail["target"] == "section:1"
    assert "duplicate section:1" in invariant_adjudications[0].detail["violation"]
    assert invariant_adjudications[0].detail["invariant_kind"] == "duplicate_label"
    assert invariant_adjudications[0].detail["invariant_path"] == "body"
    assert invariant_adjudications[0].detail["invariant"]["kind"] == "duplicate_label"
    assert invariant_adjudications[0].detail["invariant"]["child_kind"] == "section"
    assert invariant_adjudications[0].detail["invariant"]["label"] == "1"
    assert invariant_adjudications[0].detail["family"] == "tree_invariant_violation"
    assert invariant_adjudications[0].detail["blocking"] is True
    assert invariant_adjudications[0].detail["strict_disposition"] == "block"
    assert invariant_adjudications[0].detail["quirks_disposition"] == "record"


def test_apply_eu_ops_records_new_apply_step_duplication_warning() -> None:
    long_text = " ".join(["same", "text"] * 45)
    baseline = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=long_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Different text."),),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="replace-introduces-duplication",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text=long_text),
            source=OperationSource(statute_id="2026/11"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    duplication_adjudications = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "text_duplication_warning"
    ]
    assert replayed.metadata["eu_replay_applied_op_count"] == 1
    assert replayed.metadata["eu_replay_skipped_op_count"] == 0
    assert len(duplication_adjudications) == 1
    assert duplication_adjudications[0].op_id == "replace-introduces-duplication"
    assert duplication_adjudications[0].source_statute == "2026/11"
    assert duplication_adjudications[0].detail["phase"] == "apply_op"
    assert duplication_adjudications[0].detail["blocking"] is False
    assert duplication_adjudications[0].detail["strict_disposition"] == "record"
    assert duplication_adjudications[0].detail["quirks_disposition"] == "record"
    assert isinstance(duplication_adjudications[0].detail["action"], str)
    assert duplication_adjudications[0].detail["action"] == "replace"
    assert duplication_adjudications[0].detail["target"] == "section:2"
    assert duplication_adjudications[0].detail["kind"] == "duplicate_full_text"
    assert duplication_adjudications[0].detail["left"] == "section:1"
    assert duplication_adjudications[0].detail["right"] == "section:2"


def test_apply_eu_ops_does_not_repeat_apply_step_duplication_warning_without_new_surface() -> None:
    long_text = " ".join(["same", "text"] * 45)
    baseline = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=long_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Different text."),
                IRNode(kind=IRNodeKind.SECTION, label="3", text="Still different text."),),
        ),
    )
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="replace-introduces-duplication",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "2"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="2", text=long_text),
            source=OperationSource(statute_id="2026/11"),
        ),
        LegalOperation(
            op_id="replace-keeps-surface-stable",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "3"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="3", text="Replaced unique text."),
            source=OperationSource(statute_id="2026/12"),
        ),
    ]

    apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    duplication_adjudications = [
        adjudication
        for adjudication in adjudications
        if adjudication.kind == "text_duplication_warning"
        and adjudication.detail.get("phase") == "apply_op"
    ]
    assert len(duplication_adjudications) == 1
    assert duplication_adjudications[0].op_id == "replace-introduces-duplication"


def test_replay_statute_collects_eu_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_compile_ops_for_statute(_self, celex: str):
        assert celex == "32000R0000"
        return [
            LegalOperation(
                op_id="replace-missing",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "9"),)),
                payload=IRNode(kind=IRNodeKind.SECTION, label="9", text="replacement"),
            ),
        ]

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    class _Pit(IRStatute):
        pass

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return _Pit(
            statute_id=base.statute_id,
            title=base.title,
            body=base.body,
            supplements=tuple(base.supplements),
            metadata=dict(base.metadata),
        )

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops_for_statute)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result: EUReplayResult = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")
    assert len(result.adjudications) == 1
    assert result.adjudications[0].kind == "eu_replay_target_not_found"
    assert result.adjudications[0].op_id == "replace-missing"


def test_replay_statute_projects_pipeline_diagnostics_to_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_compile_ops_for_statute(self: EUReplayPipeline, celex: str):
        assert celex == "32000R0000"
        self._record_diagnostic(
            rule_id="eu_amendment_text_fetch_failed",
            celex="32000R0001",
            phase="acquisition",
            reason="simulated fetch failure",
            exc=RuntimeError("network down"),
        )
        return []

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops_for_statute)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    diagnostic_rows = [
        adjudication
        for adjudication in result.adjudications
        if adjudication.kind == "eu_amendment_text_fetch_failed"
    ]
    assert len(diagnostic_rows) == 1
    assert diagnostic_rows[0].message == "simulated fetch failure"
    assert diagnostic_rows[0].source_statute == "32000R0001"
    assert diagnostic_rows[0].detail["phase"] == "acquisition"
    assert diagnostic_rows[0].detail["strict_disposition"] == "block"
    assert diagnostic_rows[0].detail["exception_type"] == "RuntimeError"


def test_fetch_amendment_text_records_manifestation_option_diagnostics(monkeypatch, tmp_path) -> None:
    from lawvm.eu import cellar

    tree_notice = tmp_path / "32000R0001_tree.xml"
    tree_notice.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<NOTICE>
  <EXPRESSION>
    <URI><VALUE>http://example.test/expression/no-language</VALUE></URI>
    <EXPRESSION_MANIFESTED_BY_MANIFESTATION>
      <SAMEAS><URI><VALUE>http://example.test/doc-no-language.xhtml</VALUE></URI></SAMEAS>
    </EXPRESSION_MANIFESTED_BY_MANIFESTATION>
  </EXPRESSION>
  <EXPRESSION>
    <URI><VALUE>http://example.test/expression/eng</VALUE></URI>
    <EXPRESSION_USES_LANGUAGE><IDENTIFIER>eng</IDENTIFIER></EXPRESSION_USES_LANGUAGE>
    <EXPRESSION_MANIFESTED_BY_MANIFESTATION>
      <SAMEAS><URI><VALUE>http://example.test/doc.xhtml</VALUE></URI></SAMEAS>
    </EXPRESSION_MANIFESTED_BY_MANIFESTATION>
  </EXPRESSION>
  <MANIFESTATION manifestation-type="xhtml">
    <URI><VALUE>http://example.test/doc.xhtml</VALUE></URI>
    <MANIFESTATION_HAS_ITEM>
      <URI><VALUE>http://example.test/item.xhtml</VALUE></URI>
    </MANIFESTATION_HAS_ITEM>
  </MANIFESTATION>
</NOTICE>
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        cellar,
        "_request_url",
        lambda url, accept: (
            b"<html><body>The first sentence is replaced.</body></html>",
            {"url": url, "content_type": "application/xhtml+xml"},
        ),
    )

    pipeline = EUReplayPipeline(cache_dir=tmp_path)
    text = pipeline.fetch_amendment_text("32000R0001")

    assert "The first sentence is replaced." in text
    assert len(pipeline.diagnostics) == 1
    diagnostic = pipeline.diagnostics[0]
    assert diagnostic.rule_id == "eu_cellar_manifestation_option_skipped"
    assert diagnostic.phase == "acquisition"
    assert diagnostic.exception_type == "missing_expression_language"
    cellar_detail = diagnostic.detail["cellar_detail"]
    assert isinstance(cellar_detail, dict)
    assert dict(cellar_detail).get("reason_code") == "missing_expression_language"


def test_replay_statute_projects_parser_diagnostics_to_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_discover_affecting_acts(self: EUReplayPipeline, celex: str):
        assert celex == "32000R0000"
        return ["32000R0001"]

    def fake_fetch_source(self: EUReplayPipeline, celex: str, role: str):
        assert celex == "32000R0001"
        path = self.cache_dir / "amendment.xhtml"
        path.write_text("The first sentence is replaced by the following text.")
        return path

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        assert ops == []
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "discover_affecting_acts", fake_discover_affecting_acts)
    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fake_fetch_source)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    diagnostic_rows = [
        adjudication
        for adjudication in result.adjudications
        if adjudication.kind == "eu_ops_parser_segment_unparsed"
    ]
    assert len(diagnostic_rows) == 1
    assert diagnostic_rows[0].source_statute == "32000R0001"
    assert diagnostic_rows[0].detail["celex"] == "32000R0001"
    assert diagnostic_rows[0].detail["family"] == "extraction_gap"
    assert diagnostic_rows[0].detail["phase"] == "extraction"
    assert diagnostic_rows[0].detail["strict_disposition"] == "record"


def test_replay_statute_projects_unsupported_parser_action_to_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_discover_affecting_acts(self: EUReplayPipeline, celex: str):
        assert celex == "32000R0000"
        return ["32000R0001"]

    def fake_fetch_source(self: EUReplayPipeline, celex: str, role: str):
        assert celex == "32000R0001"
        path = self.cache_dir / "amendment.xhtml"
        path.write_text("Article 4 is renumbered as Article 5.")
        return path

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        assert ops == []
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "discover_affecting_acts", fake_discover_affecting_acts)
    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fake_fetch_source)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    diagnostic_rows = [
        adjudication
        for adjudication in result.adjudications
        if adjudication.kind == "eu_ops_parser_unsupported_action_segment"
    ]
    assert len(diagnostic_rows) == 1
    assert diagnostic_rows[0].source_statute == "32000R0001"
    assert diagnostic_rows[0].detail["celex"] == "32000R0001"
    assert diagnostic_rows[0].detail["family"] == "unsupported_action"
    assert diagnostic_rows[0].detail["phase"] == "extraction"
    assert diagnostic_rows[0].detail["blocking"] is True
    assert diagnostic_rows[0].detail["strict_disposition"] == "block"


def test_replay_statute_projects_unknown_operative_parser_segment_to_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_discover_affecting_acts(self: EUReplayPipeline, celex: str):
        assert celex == "32000R0000"
        return ["32000R0001"]

    def fake_fetch_source(self: EUReplayPipeline, celex: str, role: str):
        assert celex == "32000R0001"
        path = self.cache_dir / "amendment.xhtml"
        path.write_text("Article 4 is modified as follows.")
        return path

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        assert ops == []
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "discover_affecting_acts", fake_discover_affecting_acts)
    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fake_fetch_source)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    diagnostic_rows = [
        adjudication
        for adjudication in result.adjudications
        if adjudication.kind == "eu_ops_parser_unknown_operative_segment"
    ]
    assert len(diagnostic_rows) == 1
    assert diagnostic_rows[0].source_statute == "32000R0001"
    assert diagnostic_rows[0].detail["celex"] == "32000R0001"
    assert diagnostic_rows[0].detail["family"] == "unsupported_action"
    assert diagnostic_rows[0].detail["phase"] == "extraction"
    assert diagnostic_rows[0].detail["blocking"] is True
    assert diagnostic_rows[0].detail["strict_disposition"] == "block"


def test_apply_eu_ops_maps_article_targets_to_section_kind() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="article-target",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("article", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="replacement"),
            source=OperationSource(statute_id="2026/6"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert not adjudications
    assert [child.text for child in replayed.body.children] == [
        "replacement",
        "Section 2",
    ]


def test_apply_eu_ops_maps_path_kinds_case_insensitive() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="article-target-upper",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("ARTICLE", "1"),)),
            payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="replacement"),
            source=OperationSource(statute_id="2026/8"),
        ),
        LegalOperation(
            op_id="insert-point-upper",
            sequence=2,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("SECTION", "1"), ("POINT", "9"))),
            payload=IRNode(kind=IRNodeKind.ITEM, label="9", text="inserted"),
            source=OperationSource(statute_id="2026/9"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert not adjudications
    first_section = replayed.body.children[0]
    assert first_section.children == (IRNode(kind=IRNodeKind.ITEM, label="9", text="inserted"),)


def test_apply_eu_ops_maps_insert_parent_and_payload_kinds() -> None:
    baseline = _baseline_statute()
    adjudications: list[CompileAdjudication] = []
    ops = [
        LegalOperation(
            op_id="insert-point-into-article",
            sequence=1,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=(("article", "1"), ("point", "1"))),
            payload=IRNode(kind=IRNodeKind.ITEM, label="1", text="inserted"),
            source=OperationSource(statute_id="2026/7"),
        ),
    ]

    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert not adjudications
    first_section = replayed.body.children[0]
    assert first_section.children == (IRNode(kind=IRNodeKind.ITEM, label="1", text="inserted"),)


def test_replay_statute_collects_text_duplication_adjudications(monkeypatch, tmp_path) -> None:
    baseline = _duplicate_text_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_compile_ops_for_statute(_self, celex: str):
        assert celex == "32000R0000"
        return []

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops_for_statute)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result: EUReplayResult = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")
    duplicate_phases = [
        adjudication.detail.get("phase")
        for adjudication in result.adjudications
        if adjudication.kind == "text_duplication_warning"
    ]

    assert set(duplicate_phases) == {"replay_fold", "materialized"}


def test_replay_statute_collects_apply_step_and_phase_duplication_adjudications(
    monkeypatch,
    tmp_path,
) -> None:
    long_text = " ".join(["same", "text"] * 45)
    baseline = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=long_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text="Different text."),),
        ),
    )
    duplicated = IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text=long_text),
                IRNode(kind=IRNodeKind.SECTION, label="2", text=long_text),),
        ),
    )
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")

    def fake_compile_ops_for_statute(_self, celex: str):
        assert celex == "32000R0000"
        return [
            LegalOperation(
                op_id="replace-introduces-duplication",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=(("section", "2"),)),
                payload=IRNode(kind=IRNodeKind.SECTION, label="2", text=long_text),
                source=OperationSource(statute_id="2026/11"),
            ),
        ]

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return duplicated

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops_for_statute)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result: EUReplayResult = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")
    duplicate_phases = [
        adjudication.detail.get("phase")
        for adjudication in result.adjudications
        if adjudication.kind == "text_duplication_warning"
    ]

    assert duplicate_phases.count("apply_op") == 1
    assert duplicate_phases.count("replay_fold") == 1
    assert duplicate_phases.count("materialized") == 1
    for adjudication in result.adjudications:
        if adjudication.kind == "text_duplication_warning":
            assert adjudication.detail["blocking"] is False
            assert adjudication.detail["strict_disposition"] == "record"


def test_replay_statute_threads_temporal_events_into_compile_timelines(
    monkeypatch,
    tmp_path,
) -> None:
    baseline = _baseline_statute()
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")
    event = TemporalEvent(
        event_id="eu-event",
        kind="commence",
        scope=TemporalScope(),
        effective="2025-01-01",
        source=OperationSource(statute_id="32000R0000", effective="2025-01-01"),
        group_id="g:eu",
    )
    seen: dict[str, object] = {}

    def fake_compile_ops_for_statute(_self, celex: str):
        assert celex == "32000R0000"
        return []

    def fake_parse_eu_regulation_ir(_path: object, celex: str) -> IRStatute:
        assert celex == "32000R0000"
        return baseline

    def fake_compile_timelines(
        _base: IRStatute, ops, *, temporal_events=(), checked_transition_history_input=None
    ):
        seen["temporal_events"] = temporal_events
        return SimpleNamespace(
            timelines="timelines",
            issues=(),
            absence_admission_context=None,
            required_effect_influence_account=None,
        )

    def fake_materialize_pit(_timelines, as_of: str, base: IRStatute):
        return base

    monkeypatch.setattr(EUReplayPipeline, "compile_ops_for_statute", fake_compile_ops_for_statute)
    monkeypatch.setattr("lawvm.eu.pipeline.parse_eu_regulation_ir", fake_parse_eu_regulation_ir)
    monkeypatch.setattr("lawvm.eu.pipeline._compile_eu_timelines", fake_compile_timelines)
    monkeypatch.setattr("lawvm.eu.pipeline.materialize_pit", fake_materialize_pit)

    result: EUReplayResult = EUReplayPipeline(cache_dir=tmp_path).replay_statute(
        "32000R0000",
        temporal_events=(event,),
    )

    assert seen["temporal_events"] == (event,)
    assert result.temporal_events == (event,)


# ---------------------------------------------------------------------------
# Grafter annex labeling + end-to-end annex-op resolution
# (EU_ANNEX_RESOLUTION — assessment blocker #2). The grafter must lift the annex
# coordinate onto ``IRNode.label`` so an ``annex:N`` op can resolve against the
# supplements-hosted annex, and the full grammar→apply path must APPLY it.
# ---------------------------------------------------------------------------


def _parse_fmx(fmx: bytes, celex: str) -> IRStatute:
    import tempfile
    from pathlib import Path

    from lawvm.eu.grafter import parse_eu_regulation_ir

    with tempfile.NamedTemporaryFile(suffix=".xml", delete=True) as tf:
        tf.write(fmx)
        tf.flush()
        return parse_eu_regulation_ir(Path(tf.name), celex=celex)


def test_grafter_lifts_annex_coordinate_onto_label() -> None:
    """The base annex coordinate is extracted onto ``IRNode.label`` from the
    ``IDENTIFIER`` attribute AND from the ``<TITLE><TI>ANNEX N</TI></TITLE>``
    title text — so ``annex:N`` ops can resolve. Pre-fix annex nodes carried
    ``label=None`` and were unaddressable even once found in supplements."""
    fmx = (
        b'<?xml version="1.0"?>'
        b"<ACT><TITLE><TI>Base</TI></TITLE>"
        b"<ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART>"
        b"<PARAG><ALINEA>x</ALINEA></PARAG></ARTICLE></ENACTING.TERMS>"
        b'<ANNEX IDENTIFIER="II"><TITLE><TI>ANNEX II</TI></TITLE><P>a</P></ANNEX>'
        b"<ANNEX><TITLE><TI>ANNEX III</TI></TITLE><P>b</P></ANNEX>"
        b"</ACT>"
    )
    st = _parse_fmx(fmx, "32016R0044")
    labels = [s.label for s in st.supplements]
    # IDENTIFIER-derived label ("II") and title-derived label ("III").
    assert labels == ["II", "III"]


def _annex_formex(label: str, body: str) -> bytes:
    return (
        f"<ANNEX><TITLE><TI>ANNEX {label}</TI></TITLE>"
        f"<CONTENTS><GR.SEQ><P>{body}</P></GR.SEQ></CONTENTS></ANNEX>"
    ).encode()


def _annex_baseline() -> IRStatute:
    return _parse_fmx(
        b"<ACT><TITLE><TI>Base</TI></TITLE>"
        b"<ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART><P>Body.</P>"
        b"</ARTICLE></ENACTING.TERMS>"
        + _annex_formex("II", "Original II.")
        + _annex_formex("VI", "Original VI.")
        + b"</ACT>",
        "32016R0044",
    )


@pytest.mark.parametrize(
    ("payload_label", "payload_reference", "applies"),
    [
        ("II", "the Annex", False),
        ("VI", "the Annex", True),
        ("II", "Annex II", True),
        ("", "the Annex", True),
    ],
)
def test_point_annex_replacement_binds_the_source_coordinate(
    payload_label: str, payload_reference: str, applies: bool
) -> None:
    from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
    from lawvm.eu.pipeline import apply_eu_ops_conserved

    act = f"""<ACT><ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART><ALINEA>
      <P>Regulation (EU) 2016/44 is amended as follows:</P>
      <LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>
        Annex VI is replaced by the text in {payload_reference} to this Regulation.
      </TXT></NP></ITEM></LIST>
      </ALINEA></ARTICLE></ENACTING.TERMS>""".encode()
    act += _annex_formex(payload_label, "Replacement VI.") + b"</ACT>"
    base = _annex_baseline()
    lowered = lower_amending_act(act, "32017R0001", base_celex=base.statute_id)
    replay = apply_eu_ops_conserved(base, lowered.ops)

    assert [str(op.target) for op in replay.applied_ops] == (
        ["@supplements annex:VI"] if applies else []
    )
    assert [(node.label, node.text) for node in replay.statute.supplements] == [
        ("II", "Original II."),
        ("VI", "Replacement VI." if applies else "Original VI."),
    ]
    assert [(d.rule_id, str(d.target)) for d in lowered.diagnostics] == (
        [] if applies else [
            ("eu_fmx4_grammar_annex_as_set_out_payload_separate", "@supplements annex:VI")
        ]
    )


@pytest.mark.parametrize(
    ("other_clause", "numbered_point", "withheld"),
    [
        pytest.param("", False, (), id="single-reference"),
        pytest.param(
            "The Annex to this Regulation forms an integral part of this Regulation.",
            False,
            (),
            id="single-reference-with-subject-mention",
        ),
        pytest.param(
            "Annex VI is amended as set out in the Annex to this Regulation.",
            True,
            ("II", "VI"),
            id="shared-article-and-point",
        ),
        pytest.param(
            "Annex VI is replaced by the text in the Annex to this Regulation.",
            True,
            ("II", "VI"),
            id="shared-with-point-text-replacement",
        ),
        pytest.param(
            "Annex VI to Regulation (EU) 2016/45 is amended as set out in the Annex to this Regulation.",
            True,
            ("II",),
            id="shared-with-foreign-target",
        ),
        pytest.param(
            "Annex VI shall be modified as set out in the Annex to this Regulation.",
            False,
            ("II",),
            id="shared-with-unsupported-article",
        ),
        pytest.param(
            "Annex VI shall be modified as set out in the Annex to this Regulation.",
            True,
            ("II",),
            id="shared-with-unsupported-point",
        ),
        pytest.param(
            "Annex VI is replaced by text drawn from the Annex to this Regulation.",
            False,
            ("II",),
            id="shared-with-text-drawn-from-annex",
        ),
        pytest.param(
            "Annex VI shall be revised using the Annex to this Regulation.",
            True,
            ("II",),
            id="shared-with-using-annex",
        ),
        pytest.param(
            "The Annex to this Regulation shall replace Annex VI.",
            False,
            ("II",),
            id="shared-with-annex-as-operative-subject",
        ),
    ],
)
def test_unnumbered_replacement_annex_requires_a_single_reference(
    other_clause: str, numbered_point: bool, withheld: tuple[str, ...]
) -> None:
    from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
    from lawvm.eu.pipeline import apply_eu_ops_conserved

    if numbered_point:
        other_clause = (
            "<P>Regulation (EU) 2016/44 is amended as follows:</P>"
            f"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>{other_clause}</TXT></NP></ITEM></LIST>"
        )
    other_article = (
        f"<ARTICLE><TI.ART>Article 2</TI.ART><ALINEA>{other_clause}</ALINEA></ARTICLE>"
        if other_clause
        else ""
    )
    act = f"""<ACT><ENACTING.TERMS>
      <ARTICLE><TI.ART>Article 1</TI.ART>
        <ALINEA>Annex II is replaced as set out in the Annex to this Regulation.</ALINEA>
      </ARTICLE>
      {other_article}
      <ARTICLE><TI.ART>Article 3</TI.ART>
        <ALINEA><QUOT.S>Annex VI is amended as set out in the Annex to this Regulation.</QUOT.S></ALINEA>
      </ARTICLE>
    </ENACTING.TERMS><ANNEX><TITLE><TI>ANNEX</TI></TITLE>
      <CONTENTS><GR.SEQ><P>Replacement II.</P></GR.SEQ></CONTENTS>
    </ANNEX></ACT>""".encode()
    base = _annex_baseline()
    lowered = lower_amending_act(act, "32017R0001", base_celex=base.statute_id)
    replay = apply_eu_ops_conserved(base, lowered.ops)

    assert [str(op.target) for op in replay.applied_ops] == (
        [] if withheld else ["@supplements annex:II"]
    )
    assert [(node.label, node.text) for node in replay.statute.supplements] == [
        ("II", "Original II." if withheld else "Replacement II."),
        ("VI", "Original VI."),
    ]
    assert [
        str(diagnostic.target)
        for diagnostic in lowered.diagnostics
        if diagnostic.rule_id == "eu_fmx4_grammar_annex_as_set_out_payload_separate"
    ] == [f"@supplements annex:{label}" for label in withheld]


def test_archived_indirect_annex_0489_preserves_both_base_annexes() -> None:
    from farchive import Farchive

    from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
    from lawvm.eu.pipeline import apply_eu_ops_conserved

    archive_path = Path(__file__).resolve().parents[1] / "data" / "eu_cellar.farchive"
    if not archive_path.is_file():
        pytest.skip("EU Formex archive is unavailable")
    with Farchive(str(archive_path), readonly=True) as archive:
        act = archive.get("cellar://celex/32017R0489/enacted/eng/fmx4")
    if act is None:
        pytest.skip("Archived 32017R0489 Formex is unavailable")

    base = _annex_baseline()
    lowering = lower_amending_act(act, "32017R0489", base_celex="32016R0044")
    replay = apply_eu_ops_conserved(base, lowering.ops)
    assert [(node.label, node.text) for node in replay.statute.supplements] == [
        ("II", "Original II."),
        ("VI", "Original VI."),
    ]
    assert lowering.ops == []
    assert [
        (str(d.target), d.source_excerpt)
        for d in lowering.diagnostics
        if d.rule_id == "eu_fmx4_grammar_annex_indirect_instructions"
    ] == [
        (f"@supplements annex:{label}",
         "Annexes II and VI to Regulation (EU) 2016/44 are amended as set out "
         "in the Annex to this Regulation.")
        for label in ("II", "VI")
    ]


@pytest.mark.parametrize(
    ("capture", "expected_writes"),
    [
        ("inline-reversed", ("II", "VI")),
        ("separate", ("II", "VI")),
        ("swapped", ()),
        ("missing", ("II",)),
        ("duplicate", ("VI",)),
        ("empty", ("II",)),
    ],
)
@pytest.mark.parametrize("numbered_point", [False, True], ids=["article", "point"])
def test_plural_annex_replacement_requires_a_body_bound_to_each_member(
    capture: str, expected_writes: tuple[str, ...], numbered_point: bool
) -> None:
    from lawvm.eu.eu_ordering import order_eu_ops
    from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
    from lawvm.eu.pipeline import apply_eu_ops_conserved

    annex_ii = _annex_formex("II", "Replacement II.")
    annex_vi = _annex_formex("VI", "Replacement VI.")
    inline = {
        "inline-reversed": annex_vi + annex_ii,
        "duplicate": annex_ii + annex_ii + annex_vi,
    }.get(capture, b"")
    separate = {
        "separate": {"II": annex_ii, "VI": annex_vi},
        "swapped": {"II": annex_vi, "VI": annex_ii},
        "missing": {"II": annex_ii},
        "empty": {"II": annex_ii, "VI": _annex_formex("VI", "  ")},
    }.get(capture, {})

    def resolve(celex: str, label: str) -> bytes | None:
        assert celex == "32017R0001"
        return separate.get(label)

    clause = (
        b"Annexes II and VI to Regulation (EU) 2016/44 are replaced as set out "
        b"in the Annex to this Regulation."
    )
    if numbered_point:
        clause = (
            b"<P>Regulation (EU) 2016/44 is amended as follows:</P>"
            b"<LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>"
            + clause
            + b"</TXT></NP></ITEM></LIST>"
        )
    act = (
        b"<ACT><ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART><ALINEA>"
        + clause
        + b"</ALINEA></ARTICLE></ENACTING.TERMS>"
        + inline
        + b"</ACT>"
    )
    base = _annex_baseline()
    lowering = lower_amending_act(
        act, "32017R0001", base_celex=base.statute_id, resolve_separate_annex=resolve
    )
    replay = apply_eu_ops_conserved(base, order_eu_ops(lowering.ops).ops)
    assert tuple(str(op.target) for op in replay.applied_ops) == tuple(
        f"@supplements annex:{label}" for label in expected_writes
    )
    assert not replay.skipped_items
    assert [(node.label, node.text) for node in replay.statute.supplements] == [
        (label, f"Replacement {label}." if label in expected_writes else f"Original {label}.")
        for label in ("II", "VI")
    ]
    assert [(d.rule_id, str(d.target)) for d in lowering.diagnostics] == [
        ("eu_fmx4_grammar_annex_as_set_out_payload_separate", f"@supplements annex:{label}")
        for label in ("II", "VI")
        if label not in expected_writes
    ]
    assert lowering.instruction_count == lowering.covered_count + len(lowering.diagnostics) == 2


def test_annex_context_np_insert_resolves_against_supplements() -> None:
    """Full path: Annex-context NP inserts are rooted in supplements and resolve
    against a base annex, not the article body."""
    from lawvm.eu.fmx4_amendment_grammar import lower_amending_act
    from lawvm.eu.pipeline import apply_eu_ops_conserved

    base_fmx = (
        b'<?xml version="1.0"?>'
        b"<ACT><TITLE><TI>Base</TI></TITLE>"
        b"<ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART>"
        b"<PARAG><ALINEA>x</ALINEA></PARAG></ARTICLE></ENACTING.TERMS>"
        b'<ANNEX IDENTIFIER="I"><TITLE><TI>ANNEX I</TI></TITLE>'
        b"<CONTENTS><P>Original Annex I.</P></CONTENTS></ANNEX>"
        b"</ACT>"
    )
    base = _parse_fmx(base_fmx, "32019R0787")
    amender = b"""<?xml version="1.0"?>
<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 85</TI.ART>
    <ALINEA><P>Regulation (EU) 2019/787 is amended as follows:</P>
      <LIST TYPE="ARAB"><ITEM><NP><NO.P>(9)</NO.P><TXT>Annex I is amended as follows:</TXT><P>
        <LIST TYPE="alpha"><ITEM><NP><NO.P>(a)</NO.P><TXT>the following point is inserted:</TXT>
          <P><QUOT.S><NP><NO.P><QUOT.START/>9a.</NO.P><TXT>Potato spirit text.<QUOT.END/></TXT></NP></QUOT.S></P>
        </NP></ITEM></LIST>
      </P></NP></ITEM></LIST>
    </ALINEA></ARTICLE>
</ENACTING.TERMS></ACT>"""
    lowered = lower_amending_act(amender, "32024R1143", base_celex="32019R0787")
    result = apply_eu_ops_conserved(base, list(lowered.ops))

    assert result.skipped_items == ()
    assert [str(op.target) for op in result.applied_ops] == [
        "@supplements annex:I/point:9a"
    ]
    annex_i = result.statute.supplements[0]
    assert [(child.kind, child.label, child.text) for child in annex_i.children] == [
        (IRNodeKind.ITEM, "9a", "9a. Potato spirit text.")
    ]


# ---------------------------------------------------------------------------
# Archive mode: enacted witnesses from a local EU Cellar archive
# ---------------------------------------------------------------------------


def _eu_cellar_archive_path() -> Path | None:
    """The local EU Cellar archive, or ``None`` when this checkout lacks it."""
    from lawvm.ingest.farchive_paths import resolve_farchive_path

    path = resolve_farchive_path("eu_cellar.farchive", explicit_env="LAWVM_EU_FARCHIVE_DB")[0]
    return path if path.is_file() else None


def _require_archive(archive_path: Path | None) -> Path:
    if archive_path is None:
        pytest.skip("EU Cellar archive is unavailable; archive-mode acquisition is not corpus-qualified here")
    return archive_path


def _enacted_locator(celex: str, fmt: str) -> str:
    from lawvm.eu.eu_acquire import celex_locator

    return celex_locator(celex, "enacted", "eng", fmt)


def _archived_witness(archive_path: Path, celex: str, fmt: str) -> bytes:
    from farchive import Farchive

    with Farchive(str(archive_path), readonly=True) as archive:
        data = archive.get(_enacted_locator(celex, fmt))
    assert data is not None, f"{_enacted_locator(celex, fmt)} is not archived"
    return data


def _write_archive(archive_path: Path, entries: dict[str, bytes]) -> Path:
    from farchive import Farchive

    with Farchive(str(archive_path)) as archive:
        for locator, data in entries.items():
            archive.store(locator, data)
    return archive_path


def _notice_without_amendment_relations(notice_xml: bytes) -> bytes:
    """Drop the typed amendment relations from an archived FRBR tree notice."""
    from lxml import etree

    from lawvm.core.xml_parse import parse_corpus_xml

    relation_tags = ("RESOURCE_LEGAL_AMENDED_BY_RESOURCE_LEGAL", "RESOURCE_LEGAL_CORRECTED_BY")
    root = parse_corpus_xml(notice_xml)
    parents = {child: parent for parent in root.iter() for child in parent}
    removed = 0
    for element in list(root.iter()):
        if any(tag in str(element.tag) for tag in relation_tags):
            parents[element].remove(element)
            removed += 1
    assert removed, "the archived base notice carries no amendment relation to remove"
    return etree.tostring(root, encoding="utf-8")


def _notice_without_relation_start_of_validity(notice_xml: bytes, relation_celex: str) -> bytes:
    """Drop the START_OF_VALIDITY the notice attests for one amending act."""
    from lxml import etree

    from lawvm.core.xml_parse import parse_corpus_xml

    root = parse_corpus_xml(notice_xml)
    removed = 0
    for element in root.iter():
        if "RESOURCE_LEGAL_AMENDED_BY_RESOURCE_LEGAL" not in str(element.tag):
            continue
        sameas = {
            (uri.findtext("IDENTIFIER") or "").strip()
            for uri in element.findall("./SAMEAS/URI")
            if (uri.findtext("TYPE") or "").strip().casefold() == "celex"
        }
        if relation_celex not in sameas:
            continue
        annotation = element.find("./ANNOTATION")
        if annotation is None:
            continue
        for value in annotation.findall("./START_OF_VALIDITY"):
            annotation.remove(value)
            removed += 1
    assert removed, "the archived amendment relation carries no START_OF_VALIDITY to remove"
    return etree.tostring(root, encoding="utf-8")


@pytest.fixture
def archive_mode_refuses_network(monkeypatch):
    """Archive mode must never reach Cellar or any URL."""
    from lawvm.eu import cellar

    def refuse(*_args, **_kwargs):
        raise AssertionError("archive-mode acquisition reached the network")

    monkeypatch.setattr("lawvm.eu.pipeline._request_notice", refuse)
    monkeypatch.setattr(cellar, "_request_url", refuse)
    monkeypatch.setattr(cellar, "select_manifestation_option", refuse)
    monkeypatch.setattr(cellar, "urlopen", refuse)


def test_archive_mode_lowers_archived_body_amendment(tmp_path, archive_mode_refuses_network) -> None:
    """Production path: enacted base and enacted amender, from the archive only."""
    from lawvm.eu.grafter import parse_eu_regulation_ir

    archive_path = _require_archive(_eu_cellar_archive_path())
    base_celex = "32009R0754"
    amender_celex = "32011R0057"

    pipeline = EUReplayPipeline(cache_dir=tmp_path / "cache", source_archive=archive_path)
    try:
        discovered = pipeline.discover_affecting_acts(base_celex)
        ops = pipeline.compile_ops_for_statute(base_celex)
        baseline_source = pipeline._fetch_source(base_celex, "baseline")
        selections = {selection.locator: selection for selection in pipeline.source_selections}
        missing = [d for d in pipeline.diagnostics if d.rule_id == "eu_archive_locator_missing"]
    finally:
        pipeline.close()

    assert amender_celex in discovered
    (witness,) = [op for op in ops if op.op_id == f"{amender_celex}-38"]
    assert witness.action is StructuralAction.REPEAL
    assert str(witness.target) == "article:1/point:h"
    assert witness.witness_rule_id == "EU_FMX4.SUBART_POINT_REPEAL"
    assert witness.payload is None
    assert witness.source is not None
    assert witness.source.statute_id == amender_celex

    # Only enacted locators were read: no date-slug consolidation stood in.
    for selection in selections.values():
        fmt = "notice" if selection.role == "discovery-notice" else "fmx4"
        assert selection.locator == _enacted_locator(selection.celex, fmt)

    assert selections[_enacted_locator(base_celex, "notice")].sha256 == (
        "be9523d20781017fc1dc6eed9e836f306ca585615dd828952a6a6b48ca897921"
    )
    amender_selection = selections[_enacted_locator(amender_celex, "fmx4")]
    assert amender_selection.role == "amendment"
    assert amender_selection.byte_count == 77183
    assert amender_selection.sha256 == "2de0cab6e47b538f499186427e0a0f95bdd84872e73521db482c3f0e9ce1d390"
    # Every discovered amender the archive holds an enacted Formex for was read.
    assert missing == []

    assert baseline_source is not None
    assert selections[_enacted_locator(base_celex, "fmx4")].sha256 == (
        "2d7d0debc5576a640de770f5b8a8d30421dbf0c6d58a13d14b119a661048c394"
    )
    enacted = parse_eu_regulation_ir(baseline_source, celex=base_celex)
    (article_one,) = [
        node for node in enacted.body.children if node.kind is IRNodeKind.SECTION and node.label == "1"
    ]
    # The enacted base carries points (a) and (b); the repeal names point (h).
    assert [child.label for child in article_one.children if child.kind is IRNodeKind.ITEM] == ["a", "b"]


def test_archive_mode_names_missing_amender_locator_and_emits_no_op(tmp_path, archive_mode_refuses_network) -> None:
    archive_path = _require_archive(_eu_cellar_archive_path())
    base_celex = "32009R0754"
    amender_celex = "32011R0057"

    partial_archive = _write_archive(
        tmp_path / "partial.farchive",
        {
            _enacted_locator(base_celex, "notice"): _archived_witness(archive_path, base_celex, "notice"),
            # Another manifestation of the amending act is archived; the enacted
            # Formex that carries the instruction is not.
            _enacted_locator(amender_celex, "notice"): _archived_witness(archive_path, amender_celex, "notice"),
        },
    )

    pipeline = EUReplayPipeline(cache_dir=tmp_path / "cache", source_archive=partial_archive)
    try:
        discovered = pipeline.discover_affecting_acts(base_celex)
        ops = pipeline.compile_ops_for_statute(base_celex)
        missing = [d for d in pipeline.diagnostics if d.rule_id == "eu_archive_locator_missing"]
        selections = {selection.locator for selection in pipeline.source_selections}
    finally:
        pipeline.close()

    assert amender_celex in discovered
    assert ops == []
    assert {diagnostic.detail["locator"] for diagnostic in missing} == {
        _enacted_locator(celex, "fmx4") for celex in discovered
    }
    assert selections == {_enacted_locator(base_celex, "notice")}


def test_archive_mode_does_not_discover_without_the_amendment_relation(tmp_path, archive_mode_refuses_network) -> None:
    archive_path = _require_archive(_eu_cellar_archive_path())
    base_celex = "32009R0754"
    amender_celex = "32011R0057"

    stripped_archive = _write_archive(
        tmp_path / "stripped.farchive",
        {
            _enacted_locator(base_celex, "notice"): _notice_without_amendment_relations(
                _archived_witness(archive_path, base_celex, "notice")
            ),
            # The amending act is archived; nothing in the notice names it.
            _enacted_locator(amender_celex, "fmx4"): _archived_witness(archive_path, amender_celex, "fmx4"),
        },
    )

    pipeline = EUReplayPipeline(cache_dir=tmp_path / "cache", source_archive=stripped_archive)
    try:
        discovered = pipeline.discover_affecting_acts(base_celex)
        ops = pipeline.compile_ops_for_statute(base_celex)
        selections = {selection.locator for selection in pipeline.source_selections}
    finally:
        pipeline.close()

    assert discovered == []
    assert ops == []
    assert selections == {_enacted_locator(base_celex, "notice")}


def test_archive_mode_threads_relation_start_of_validity(tmp_path, archive_mode_refuses_network) -> None:
    """The archived date-of-application reaches the op and replay enforces the boundary."""
    archive_path = _require_archive(_eu_cellar_archive_path())
    base_celex = "32007R1547"
    amender_celex = "32010R1126"

    pipeline = EUReplayPipeline(cache_dir=tmp_path / "cache", source_archive=archive_path)
    try:
        ops = pipeline.compile_ops_for_statute(base_celex)
        ambiguous = [
            diagnostic
            for diagnostic in pipeline.diagnostics
            if diagnostic.rule_id == "eu_archive_amendment_date_ambiguous"
        ]
    finally:
        pipeline.close()

    (witness,) = [op for op in ops if op.op_id == f"{amender_celex}-1"]
    assert witness.source is not None
    assert witness.source.effective == "2012-01-01"
    assert ambiguous == []

    event = TemporalEvent(
        event_id="archived-start-of-validity",
        kind="commence",
        scope=TemporalScope(target_statute=base_celex),
        target_operation=TemporalOperationSelector(
            source_statute=amender_celex, operation_id=f"{amender_celex}-1"
        ),
        effective=witness.source.effective,
    )
    expected = {
        "2011-12-31": (
            "The Republic of Cape Verde shall be removed from the list of beneficiaries of the "
            "special arrangement for least developed countries in Annex I to Regulation (EC) "
            "No 980/2005, with effect from 1 January 2011."
        ),
        "2012-01-01": (
            "The Republic of Cape Verde shall be removed from the list of beneficiaries of the "
            "special arrangement for the least-developed countries in Annex I to Regulation (EC) "
            "No 732/2008, with effect from 1 January 2012 ."
        ),
    }
    for cutoff, text in expected.items():
        replay = EUReplayPipeline(cache_dir=tmp_path / cutoff, source_archive=archive_path)
        try:
            result = replay.replay_statute(base_celex, cutoff_date=cutoff, temporal_events=(event,))
        finally:
            replay.close()
        assert result.error is None
        assert result.replayed is not None
        (article_one,) = [
            node
            for node in result.replayed.body.children
            if node.kind is IRNodeKind.SECTION and node.label == "1"
        ]
        assert " ".join(article_one.text.split()) == text


def test_archive_mode_does_not_invent_a_relation_date(tmp_path, archive_mode_refuses_network) -> None:
    """Without the attested date the op stays undated and a dated query refuses."""
    archive_path = _require_archive(_eu_cellar_archive_path())
    base_celex = "32007R1547"
    amender_celex = "32010R1126"

    undated_archive = _write_archive(
        tmp_path / "undated.farchive",
        {
            _enacted_locator(base_celex, "notice"): _notice_without_relation_start_of_validity(
                _archived_witness(archive_path, base_celex, "notice"), amender_celex
            ),
            _enacted_locator(base_celex, "fmx4"): _archived_witness(archive_path, base_celex, "fmx4"),
            _enacted_locator(amender_celex, "fmx4"): _archived_witness(archive_path, amender_celex, "fmx4"),
        },
    )

    pipeline = EUReplayPipeline(cache_dir=tmp_path / "cache", source_archive=undated_archive)
    try:
        ops = pipeline.compile_ops_for_statute(base_celex)
        result = pipeline.replay_statute(base_celex, cutoff_date="2012-01-01")
    finally:
        pipeline.close()

    (witness,) = [op for op in ops if op.op_id == f"{amender_celex}-1"]
    assert witness.source is not None
    assert witness.source.effective == ""
    assert result.error == (
        "EU replay cannot answer a dated query without the amending operations' application dates."
    )
    assert result.replayed is None
