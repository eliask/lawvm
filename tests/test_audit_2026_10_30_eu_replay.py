"""Default EU replay must not report a complete statute for a missing act or an empty extraction."""

from argparse import Namespace

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.eu.pipeline import EUReplayPipeline
from lawvm.tools import eu_replay

_CELEX = "32000R0000"
_ACT = "32000R0001"
_EMPTY_EXTRACTION = "eu_replay_empty_operative_extraction"


def _article_statute() -> IRStatute:
    return IRStatute(
        statute_id=_CELEX,
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Article 1 stands."),),
        ),
    )


def _prepare(monkeypatch, tmp_path, *, acts: list[str], fetch) -> None:
    (tmp_path / f"{_CELEX}_baseline.xhtml").write_text("<dummy/>")
    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, _celex: list(acts),
    )
    monkeypatch.setattr("lawvm.eu.pipeline._request_notice", lambda _notice: (b"<notice/>", {}))
    monkeypatch.setattr(
        "lawvm.eu.cellar.select_manifestation_option",
        lambda *args, **kwargs: {
            "manifestation_type": "xhtml",
            "items": [],
            "manifestation_uri": {"value": "https://offline.local/amendment.xhtml"},
        },
    )
    monkeypatch.setattr("lawvm.eu.cellar._request_url", lambda url, accept: (fetch().encode(), {}))
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir",
        lambda _path, celex: _article_statute(),
    )


def _cli_args(tmp_path) -> Namespace:
    return Namespace(
        celex=_CELEX,
        pit_date=None,
        format="text",
        json=False,
        cache_dir=str(tmp_path),
    )


def _forbid_apply(monkeypatch) -> None:
    def _boom(*_args, **_kwargs):
        raise AssertionError("empty or failed acquisition must not be applied")

    monkeypatch.setattr("lawvm.eu.pipeline.apply_eu_ops_conserved", _boom)


def test_unavailable_affecting_act_is_not_a_complete_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)

    def fail_fetch():
        raise RuntimeError("cellar down")

    _prepare(monkeypatch, tmp_path, acts=[_ACT], fetch=fail_fetch)
    _forbid_apply(monkeypatch)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    assert result.timelines is None
    assert result.apply_filter_result is None
    assert result.error
    assert "eu_amendment_text_fetch_failed" in result.error
    assert any(
        row.kind == "eu_amendment_text_fetch_failed" and row.blocking
        for row in result.adjudications
    )
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match="eu_amendment_text_fetch_failed"):
        eu_replay.main(_cli_args(tmp_path))


def test_empty_fetch_is_not_a_complete_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    _prepare(monkeypatch, tmp_path, acts=[_ACT], fetch=lambda: "")
    _forbid_apply(monkeypatch)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    assert result.error
    assert "eu_amendment_text_empty" in result.error
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match="eu_amendment_text_empty"):
        eu_replay.main(_cli_args(tmp_path))


def test_nonempty_source_with_empty_operative_list_is_not_a_complete_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    source = "This Regulation concerns administrative cooperation and enters into force today."
    _prepare(monkeypatch, tmp_path, acts=[_ACT], fetch=lambda: source)
    _forbid_apply(monkeypatch)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    assert result.ops == []
    assert result.timelines is None
    assert result.apply_filter_result is None
    assert result.error
    assert _EMPTY_EXTRACTION in result.error
    rows = [row for row in result.adjudications if row.kind == _EMPTY_EXTRACTION]
    assert len(rows) == 1
    assert rows[0].blocking is True
    assert rows[0].source_statute == _ACT
    assert rows[0].phase == "extraction"
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match=_EMPTY_EXTRACTION):
        eu_replay.main(_cli_args(tmp_path))


def test_unsupported_verb_with_no_ops_is_not_a_complete_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    _prepare(
        monkeypatch,
        tmp_path,
        acts=[_ACT],
        fetch=lambda: "Article 1 shall expire.",
    )
    _forbid_apply(monkeypatch)

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    kinds = {row.kind for row in result.adjudications}
    assert _EMPTY_EXTRACTION in kinds
    assert "eu_ops_parser_unsupported_action_segment" in kinds
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match=_EMPTY_EXTRACTION):
        eu_replay.main(_cli_args(tmp_path))


def test_cli_refuses_empty_extraction_even_if_a_body_is_set() -> None:
    result = type(
        "Result",
        (),
        {
            "error": None,
            "replayed": _article_statute(),
            "adjudications": [
                type(
                    "Row",
                    (),
                    {
                        "kind": _EMPTY_EXTRACTION,
                        "blocking": True,
                    },
                )()
            ],
        },
    )()

    refusal = eu_replay._success_refusal(result)

    assert refusal is not None
    assert _EMPTY_EXTRACTION in refusal


def test_regex_residual_only_is_not_a_successful_replay(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    _prepare(
        monkeypatch,
        tmp_path,
        acts=[_ACT],
        fetch=lambda: "Article 1 is repealed.",
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.replayed is None
    assert result.timelines is None
    assert result.error
    assert "eu_replay_regex_residual_non_executable" in result.error
    assert _EMPTY_EXTRACTION not in result.error
    assert _EMPTY_EXTRACTION not in {row.kind for row in result.adjudications}
    assert any(
        row.kind == "eu_replay_regex_residual_non_executable" for row in result.adjudications
    )
    assert [child.text for child in result.baseline.body.children] == ["Article 1 stands."]
    assert eu_replay._success_refusal(result)
    with pytest.raises(RuntimeError, match="eu_replay_regex_residual_non_executable"):
        eu_replay.main(_cli_args(tmp_path))


def test_no_affecting_acts_still_reconstructs_the_baseline(monkeypatch, tmp_path, capsys) -> None:
    _prepare(monkeypatch, tmp_path, acts=[], fetch=lambda: "unused")

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_CELEX)

    assert result.error is None
    assert result.replayed is not None
    assert [child.text for child in result.replayed.body.children] == ["Article 1 stands."]
    assert _EMPTY_EXTRACTION not in {row.kind for row in result.adjudications}
    assert eu_replay._success_refusal(result) is None
    eu_replay.main(_cli_args(tmp_path))
    assert "EU Replay" in capsys.readouterr().out
