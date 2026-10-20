"""Regression coverage for the shared Finlex enacting-formula seam."""


from farchive import Farchive
from lxml import etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.expression_lane import (
    ExpressionLaneSourceMissing,
    FinlandExpressionLane,
)
from lawvm.finland.metadata import get_johtolause_from_tree
from lawvm.finland.transparent_store import TransparentCorpusStore


def test_real_1995_1171_swedish_formula_keeps_all_operative_clauses() -> None:
    """The Swedish expression is not truncated to its final block tail."""

    archive_path = resolve_farchive_path("finlex.farchive")[0]
    if not archive_path.exists():
        pytest.skip("real Finlex archive is not present")

    store = TransparentCorpusStore(
        Farchive(str(archive_path), readonly=True),
        cache_only=True,
    )
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        try:
            pair = lane.source_pair(store, "1995/1171")
        except ExpressionLaneSourceMissing:
            pytest.skip("the local archive lacks the 1995/1171 FI/SV expression pair")
        johtolause = get_johtolause_from_tree(etree.fromstring(pair.payload_bytes))
    finally:
        store.close()

    assert "upphävs" in johtolause
    assert "ändras" in johtolause
    assert "fogas" in johtolause
