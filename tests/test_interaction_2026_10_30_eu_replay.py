"""EU replay must not report success from a fetch failure, a verb-regex repeal, or a first-hit path."""

from argparse import Namespace

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.eu.ops_parser import EU_OPS_PARSER_REGEX_RESIDUAL, EUOpsParser
from lawvm.eu.pipeline import (
    EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE,
    EU_REPLAY_TARGET_NOT_FOUND,
    EUReplayPipeline,
    apply_eu_ops,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.tools import eu_replay


def _article_statute() -> IRStatute:
    return IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Article 1 stands."),),
        ),
    )


def test_fetch_exception_does_not_yield_a_successful_replay(monkeypatch, tmp_path) -> None:
    baseline_path = tmp_path / "32000R0000_baseline.xhtml"
    baseline_path.write_text("<dummy/>")
    (tmp_path / "32000R0001_tree.xml").write_text("<tree/>")

    def fail_manifestation(*_args, **_kwargs):
        raise RuntimeError("cellar down")

    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, _celex: ["32000R0001"],
    )
    monkeypatch.setattr("lawvm.eu.cellar.select_manifestation_option", fail_manifestation)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: _article_statute(),
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    assert result.replayed is None
    assert result.error
    assert "eu_amendment_text_fetch_failed" in result.error
    fetch_rows = [
        row for row in result.adjudications if row.kind == "eu_amendment_text_fetch_failed"
    ]
    assert len(fetch_rows) == 1
    assert fetch_rows[0].blocking is True
    assert eu_replay._success_refusal(result)


def test_discovery_exception_does_not_yield_a_successful_replay(monkeypatch, tmp_path) -> None:
    (tmp_path / "32000R0000_baseline.xhtml").write_text("<dummy/>")

    def fail_notice(_notice):
        raise RuntimeError("cellar down")

    monkeypatch.setattr("lawvm.eu.pipeline._request_notice", fail_notice)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: _article_statute(),
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    assert result.replayed is None
    assert result.error
    assert "eu_affecting_discovery_failed" in result.error
    assert any(
        row.kind == "eu_affecting_discovery_failed" and row.blocking
        for row in result.adjudications
    )


def test_tool_does_not_treat_fetch_failure_with_a_body_as_success(monkeypatch) -> None:
    def fake_replay(_self, celex: str, cutoff_date: str | None = None):
        return type(
            "Result",
            (),
            {
                "celex": celex,
                "ops": [],
                "replayed": _article_statute(),
                "error": None,
                "timelines": None,
                "adjudications": [
                    CompileAdjudication(
                        kind="eu_amendment_text_fetch_failed",
                        message="fetch failed",
                        source_statute="32000R0001",
                        blocking=True,
                        phase="acquisition",
                        detail={},
                    )
                ],
            },
        )()

    monkeypatch.setattr("lawvm.eu.pipeline.EUReplayPipeline.replay_statute", fake_replay)

    with pytest.raises(RuntimeError, match="eu_amendment_text_fetch_failed"):
        eu_replay.main(
            Namespace(
                celex="32000R0000",
                pit_date=None,
                format="text",
                json=False,
                cache_dir=".cache/eu_replay",
            )
        )


def test_verb_only_repeal_string_does_not_repeal_when_only_regex_residual_exists() -> None:
    baseline = _article_statute()
    ops = EUOpsParser().extract_ops("Article 1 is repealed.")

    assert ops
    assert all(EU_OPS_PARSER_REGEX_RESIDUAL in op.provenance_tags for op in ops)
    assert all(op.witness_rule_id == EU_OPS_PARSER_REGEX_RESIDUAL for op in ops)

    adjudications: list[CompileAdjudication] = []
    replayed = apply_eu_ops(baseline, ops, adjudications_out=adjudications)

    assert [child.text for child in replayed.body.children] == ["Article 1 stands."]
    assert [row.kind for row in adjudications] == [EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE]
    assert replayed.metadata["eu_replay_applied_op_count"] == 0
    assert replayed.metadata["eu_replay_skipped_op_count"] == 1


def test_verb_only_repeal_fetched_as_text_does_not_repeal(monkeypatch, tmp_path) -> None:
    (tmp_path / "32000R0000_baseline.xhtml").write_text("<dummy/>")
    amendment = tmp_path / "32000R0001_amendment.xhtml"
    amendment.write_text("<html><p>Article 1 is repealed.</p></html>")
    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, _celex: ["32000R0001"],
    )
    monkeypatch.setattr(
        EUReplayPipeline,
        "_fetch_source",
        lambda _self, _celex, _role: amendment,
    )
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: _article_statute(),
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute("32000R0000")

    assert result.replayed is None
    assert result.timelines is None
    assert result.error
    assert EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE in result.error
    assert [child.text for child in result.baseline.body.children] == ["Article 1 stands."]
    assert any(row.kind == EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE for row in result.adjudications)
    assert eu_replay._success_refusal(result)


def _two_point_a_statute() -> IRStatute:
    def point(text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.ITEM, label="a", text=text)

    return IRStatute(
        statute_id="32000R0000",
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="5",
                    children=(
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="1",
                            children=(point("first"),),
                        ),
                        IRNode(
                            kind=IRNodeKind.PARAGRAPH,
                            label="2",
                            children=(point("second"),),
                        ),
                    ),
                ),
            ),
        ),
    )


def _point_texts(statute: IRStatute) -> list[str]:
    article = statute.body.children[0]
    return [paragraph.children[0].text or "" for paragraph in article.children]


def test_two_point_a_nodes_follow_the_full_path_or_are_rejected() -> None:
    baseline = _two_point_a_statute()
    partial = LegalOperation(
        op_id="partial-point-a",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("article", "5"), ("point", "a"))),
        payload=IRNode(kind=IRNodeKind.ITEM, label="a", text="hijack"),
        source=OperationSource(statute_id="32000R0001"),
    )
    partial_adjudications: list[CompileAdjudication] = []
    partial_replayed = apply_eu_ops(baseline, [partial], adjudications_out=partial_adjudications)

    assert _point_texts(partial_replayed) == ["first", "second"]
    assert [row.kind for row in partial_adjudications] == [EU_REPLAY_TARGET_NOT_FOUND]

    full = LegalOperation(
        op_id="full-point-a",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(
            path=(("article", "5"), ("paragraph", "2"), ("point", "a"))
        ),
        payload=IRNode(kind=IRNodeKind.ITEM, label="a", text="updated"),
        source=OperationSource(statute_id="32000R0001"),
    )
    full_adjudications: list[CompileAdjudication] = []
    full_replayed = apply_eu_ops(baseline, [full], adjudications_out=full_adjudications)

    assert full_adjudications == []
    assert _point_texts(full_replayed) == ["first", "updated"]

    repeal = LegalOperation(
        op_id="partial-repeal-point-a",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("article", "5"), ("point", "a"))),
        source=OperationSource(statute_id="32000R0001"),
    )
    repeal_adjudications: list[CompileAdjudication] = []
    repeal_replayed = apply_eu_ops(baseline, [repeal], adjudications_out=repeal_adjudications)

    assert _point_texts(repeal_replayed) == ["first", "second"]
    assert [row.kind for row in repeal_adjudications] == [EU_REPLAY_TARGET_NOT_FOUND]
