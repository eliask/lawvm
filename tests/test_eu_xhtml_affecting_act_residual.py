"""An EU affecting act available only as XHTML prose is one blocking residual.

No grammar lowers tag-stripped XHTML, so the act mints no operation. Its text is
an ``eu_replay_regex_residual_non_executable`` extraction residual that refuses
the whole replay, also when other affecting acts lowered from Formex: a replay
that silently lacks one amender's changes is not a successful replay.
"""

from pathlib import Path

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.eu.pipeline import EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE, EUReplayPipeline
from lawvm.tools import eu_replay

_BASE = "32016R0044"
_FORMEX = b"""<?xml version="1.0"?>
<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 1</TI.ART>
    <ALINEA><P>Article 5 of Regulation (EU) 2016/44 is replaced by the following:</P>
      <QUOT.S><ARTICLE><TI.ART><QUOT.START/>Article 5</TI.ART>
        <ALINEA>The Council shall report.<QUOT.END/></ALINEA></ARTICLE></QUOT.S>
    </ALINEA>
  </ARTICLE>
</ENACTING.TERMS></ACT>"""
_XHTML = "<html><p>Article 6 of Regulation (EU) 2016/44 is deleted.</p></html>"


def _baseline() -> IRStatute:
    return IRStatute(
        statute_id=_BASE,
        title="baseline",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="5", text="Article 5 stands."),
                IRNode(kind=IRNodeKind.SECTION, label="6", text="Article 6 stands."),
            ),
        ),
    )


def test_xhtml_affecting_act_refuses_a_mixed_replay(monkeypatch, tmp_path: Path) -> None:
    (tmp_path / f"{_BASE}_baseline.xhtml").write_text("<dummy/>")
    monkeypatch.setattr(
        EUReplayPipeline,
        "discover_affecting_acts",
        lambda _self, _celex: ["32020R0001", "32020R0002"],
    )

    def fetch(_self, celex: str, role: str):
        if celex == "32020R0001":
            path = tmp_path / f"{celex}.fmx4"
            path.write_bytes(_FORMEX)
        else:
            path = tmp_path / f"{celex}.xhtml"
            path.write_text(_XHTML)
        return path

    monkeypatch.setattr(EUReplayPipeline, "_fetch_source", fetch)
    monkeypatch.setattr(
        "lawvm.eu.pipeline.parse_eu_regulation_ir", lambda _path, celex: _baseline()
    )

    result = EUReplayPipeline(cache_dir=tmp_path).replay_statute(_BASE)

    assert result.replayed is None
    assert result.error and EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE in result.error
    (row,) = [
        row for row in result.adjudications if row.kind == EU_REPLAY_REGEX_RESIDUAL_NON_EXECUTABLE
    ]
    assert row.source_statute == "32020R0002"
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert row.detail["detail"]["source_excerpt"] == (
        "Article 6 of Regulation (EU) 2016/44 is deleted."
    )
    # Only the Formex act contributes an operation; the XHTML act mints none.
    assert [(op.source.statute_id if op.source else "", str(op.target)) for op in result.ops] == [
        ("32020R0001", "article:5")
    ]
    assert [child.text for child in result.baseline.body.children] == [
        "Article 5 stands.",
        "Article 6 stands.",
    ]
    assert eu_replay._success_refusal(result)
