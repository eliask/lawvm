from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_replay_regime import UKReplayRegime
from lawvm.uk_legislation.enacted_base_loader import load_enacted_base
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


def _walk(node: IRNode):
    yield node
    for child in node.children:
        yield from _walk(child)


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive").exists(),
    reason="UK farchive is not available",
)
def test_real_2023_28_mixed_body_heading_substitution_replays_source_first() -> None:
    """The archived Sch. 2 para. 11(4) operation reaches body and heading."""

    from farchive import Farchive

    db_path = Path(__file__).resolve().parents[1] / "data" / "uk_legislation.farchive"
    enacted_url = "https://www.legislation.gov.uk/ukpga/2023/28/enacted/data.xml"
    regime = UKReplayRegime(
        allow_metadata_backfill=False,
        allow_oracle_alignment=False,
        applicability_mode="effective_date_plus_feed_applied",
        authority_mode="source_text_only",
        allow_metadata_only_effects=False,
    )
    lowering: list[dict[str, object]] = []

    with Farchive(str(db_path), readonly=True) as archive:
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/2023/28",
            archive=archive,
            allow_metadata_backfill=regime.allow_metadata_backfill,
            applicability_mode=regime.applicability_mode,
            authority_mode=regime.authority_mode,
            allow_metadata_only_effects=regime.allow_metadata_only_effects,
            lowering_rejections_out=lowering,
        )
        enacted_bytes = archive.get(enacted_url)
        assert enacted_bytes is not None
        base = load_enacted_base(
            "ukpga/2023/28",
            enacted_bytes,
            archive,
            source_path=enacted_url,
        ).base_ir

    mixed_ops = [
        op
        for op in ops
        if op.target.path == (("section", "17"),)
        and op.text_patch is not None
        and op.text_patch.selector.match_text == "retained EU"
    ]
    assert len(mixed_ops) == 1
    assert mixed_ops[0].text_patch is not None
    assert mixed_ops[0].text_patch.replacement == "assimilated"
    assert not any(
        row.get("rule_id") == "uk_effect_overlap_substitution_unlowered"
        and row.get("blocking") is True
        for row in lowering
    )

    replayed = replay_uk_ops(base, ops)
    section = next(
        node
        for node in _walk(replayed.body)
        if node.kind is IRNodeKind.SECTION and node.label == "17"
    )
    heading = next(child for child in section.children if child.kind is IRNodeKind.HEADING)
    assert "assimilated law dashboard" in heading.text
    subsection_three = next(
        child
        for child in section.children
        if child.kind is IRNodeKind.SUBSECTION and child.label == "3"
    )
    assert "assimilated law" in subsection_three.text
