"""A verb-regex-only EU replay is a named failure, not an unamended success."""

from argparse import Namespace
from types import SimpleNamespace

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.eu.pipeline import EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE, EUReplayPipeline
from lawvm.tools import eu_replay

_CELEX = "32000R0000"
_ACTS = ("32000R0001", "32000R0002")


def _article_statute() -> IRStatute:
    return IRStatute(
        statute_id=_CELEX,
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Article 1 stands."),),
        ),
    )


def test_two_verb_regex_acts_are_not_a_successful_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    (tmp_path / f"{_CELEX}_baseline.xhtml").write_text("<dummy/>")
    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, _celex: list(_ACTS),
    )

    def fetch(_self, celex: str, role: str):
        assert celex in _ACTS
        path = tmp_path / f"{celex}.xhtml"
        path.write_text("Article 1 is repealed." if celex == _ACTS[0] else "Article 2 is replaced.")
        return path

    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fetch)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: _article_statute(),
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    assert result.timelines is None
    assert result.error
    assert EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE in result.error
    assert "eu_replay_empty_operative_extraction" not in result.error
    assert [child.text for child in result.baseline.body.children] == ["Article 1 stands."]
    residual_rows = [
        row for row in result.adjudications if row.kind == EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE
    ]
    assert len(residual_rows) == 2
    assert all(row.blocking and row.phase == "extraction" for row in residual_rows)
    assert result.ops == []
    assert result.apply_filter_result is None
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match=EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE):
        eu_replay.main(
            Namespace(
                celex=_CELEX,
                pit_date=None,
                format="text",
                json=False,
                cache_dir=str(tmp_path),
            )
        )


def test_tool_refuses_residual_only_filter_even_when_error_is_unset() -> None:
    result = SimpleNamespace(
        error=None,
        replayed=_article_statute(),
        adjudications=(),
        apply_filter_result=SimpleNamespace(
            accepted_items=(),
            rejected_items=(
                SimpleNamespace(reason_code=EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE),
            ),
        ),
    )

    refusal = eu_replay._success_refusal(result)

    assert refusal is not None
    assert EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE in refusal


def test_tool_does_not_treat_a_target_miss_as_residual_only() -> None:
    result = SimpleNamespace(
        error=None,
        replayed=_article_statute(),
        adjudications=(),
        apply_filter_result=SimpleNamespace(
            accepted_items=(),
            rejected_items=(SimpleNamespace(reason_code="eu_replay_target_not_found"),),
        ),
    )

    assert eu_replay._success_refusal(result) is None


def test_tool_does_not_treat_a_mixed_acceptance_as_residual_only() -> None:
    result = SimpleNamespace(
        error=None,
        replayed=_article_statute(),
        adjudications=(),
        apply_filter_result=SimpleNamespace(
            accepted_items=(object(),),
            rejected_items=(
                SimpleNamespace(reason_code=EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE),
            ),
        ),
    )

    assert eu_replay._success_refusal(result) is None
