"""Legal-PIT whole-section true removals through the ordinary parent history.

The 1992/1015 amendment repeals 5, 8, 9 and 10 § outright while replacing
2 §:n 2 momentti and 15 §. The production path for 1988/718 is the ordinary
verified parent history; the materialized state and `lawvm show` are the real
consumers. The checked member-emission relation for a single-section repeal is
covered separately by `test_fi_single_section_removal_member_emission.py`
(`2016/607` / `2020/681`).
"""

from __future__ import annotations

import pytest

from lawvm.core import tree_ops
from lawvm.core.ir import LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.finland.replay_entrypoint import ReplayXmlRequest, replay_xml
from lawvm.finland.statute import ReplayResult

_SECTION_TARGETS = {
    (("section", "5"),),
    (("section", "8"),),
    (("section", "9"),),
    (("section", "10"),),
}


@pytest.fixture(scope="module")
def pit_1993() -> ReplayResult:
    return replay_xml(
        request=ReplayXmlRequest(
            parent_id="1988/718",
            mode="legal_pit",
            as_of="1993-01-01",
            quiet=True,
        )
    )


def test_1988_718_1993_timelines_hold_true_section_removals(
    pit_1993: ReplayResult,
) -> None:
    timelines = pit_1993.products.timelines
    assert timelines is not None

    for target in sorted(_SECTION_TARGETS):
        timeline = timelines[LegalAddress(path=target)]
        assert any(
            version.effective == "1993-01-01" and version.content is None
            for version in timeline.versions
        )

    replacement = timelines[LegalAddress(path=(("section", "15"),))]
    replacement_text = " ".join(
        irnode_to_text(version.content)
        for version in replacement.versions
        if version.effective == "1993-01-01" and version.content is not None
    )
    assert "31 päivään joulukuuta 1996" in replacement_text


def test_1988_718_1993_materialized_state_holds_removals_and_replacements(
    pit_1993: ReplayResult,
) -> None:
    ir = pit_1993.products.materialized_state.ir

    for target in sorted(_SECTION_TARGETS):
        assert tree_ops.resolve(ir, target) is None

    replacement = tree_ops.resolve(
        ir, (("section", "15"), ("subsection", "1"), ("content", ""))
    )
    assert replacement is not None
    assert "31 päivään joulukuuta 1996" in replacement.text

    subsection_two = tree_ops.resolve(
        ir, (("section", "2"), ("subsection", "2"), ("content", ""))
    )
    assert subsection_two is not None
    assert subsection_two.text.startswith("Vuoden 1993 alusta lukien")

    section_six = tree_ops.resolve(ir, (("section", "6"), ("subsection", "2")))
    assert section_six is not None
    remaining_labels = {
        child.label
        for child in section_six.children
        if child.kind.value == "paragraph"
    }
    assert remaining_labels == {"1", "3", "7", "8", "9"}
