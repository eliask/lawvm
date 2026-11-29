"""CTSF wording elisions are frontend-supplied; the kernel applies none.

``core/ctsf.to_ctsf`` used to strip the Finlex former-wording banner and the
label-redundant momentti / digit-item ordinal from every wording facet.  Those
rules now live in ``lawvm.finland.ctsf_fi_rules`` and reach CTSF only when the
FI call site passes ``FI_CTSF_WORDING_ELISIONS``.  These tests pin both sides:
the kernel without elisions sees the banner as wording, the FI attribution
consumer still equates it and records the same witness it did before.
"""

from lawvm.core.ctsf import collect_elisions, ctsf_equal, ctsf_witness, to_ctsf
from lawvm.core.ctsf_residual_report import residual_set_report
from lawvm.finland.ctsf_fi_rules import (
    DIGIT_ITEM_RENESTING_RULE_ID,
    FI_CTSF_WORDING_ELISIONS,
    FORMER_WORDING_RULE_ID,
    MOMENTTI_ORDINAL_RULE_ID,
)
from lawvm.finland.fi_fi_attribution import FiFiStateCoordinate, attribute_fi_fi_comparisons
from lawvm.finland.structural_section_comparison import StructuralSectionComparison
from lawvm.semantic.diff import semantic_diff
from lawvm.semantic.model import (
    SemanticDiffEvent,
    SemanticStructureFacet,
    SemanticStructureNode,
)

_BANNER = "Uusi teksti tässä. Aiempi sanamuoto kuuluu: Vanha teksti oli tämä."


def _unit(kind: str, label: str, text: str) -> SemanticStructureNode:
    return SemanticStructureNode(
        kind=kind,
        label=label,
        label_basis="explicit",
        facets=(SemanticStructureFacet(kind="wording", text=text),),
    )


def test_kernel_without_frontend_elisions_keeps_banner_as_wording() -> None:
    clean = to_ctsf(_unit("section", "3", "Uusi teksti tässä."))
    banner = to_ctsf(_unit("section", "3", _BANNER))
    assert not ctsf_equal(clean, banner)
    assert "aiempi sanamuoto" in banner.normalized_text.lower()
    assert FORMER_WORDING_RULE_ID not in {e.rule_id for e in collect_elisions(banner)}


def test_kernel_without_frontend_elisions_keeps_label_equal_item_prefix() -> None:
    assert not ctsf_equal(
        to_ctsf(_unit("item", "3", "kohdan teksti")),
        to_ctsf(_unit("item", "3", "3) kohdan teksti")),
    )


def test_literal_ordinal_survives_shared_semantic_comparison_and_ctsf() -> None:
    from lawvm.finland.ctsf_fi_rules import fi_printed_ordinal_wording
    from lawvm.semantic.contracts import build_semantic_diff_support

    clean = _unit("subsection", "2", "Payment is due")
    printed = _unit("subsection", "2", "2. Payment is due")
    assert not ctsf_equal(to_ctsf(clean), to_ctsf(printed))
    assert to_ctsf(printed).normalized_text == "2. Payment is due"
    diff = build_semantic_diff_support(clean, printed)["semantic_diff"]
    assert diff["text"] and diff["events"][0]["right_text"] == "2. Payment is due"
    fi_diff = build_semantic_diff_support(clean, printed, ordinal_reader=fi_printed_ordinal_wording)["semantic_diff"]
    assert fi_diff["text"] == 0
    assert fi_diff["events"] == []
    assert ctsf_equal(to_ctsf(clean), to_ctsf(printed, wording_elisions=FI_CTSF_WORDING_ELISIONS))


def test_exact_content_anchors_use_the_frontends_printed_ordinal_rule() -> None:
    from lawvm.finland.ctsf_fi_rules import fi_printed_ordinal_wording
    from lawvm.semantic.contracts import build_semantic_support

    def section(label: str, wording: str) -> SemanticStructureNode:
        child = SemanticStructureNode(
            kind="subsection", label=label, label_basis="ordinal_fallback", text=wording,
        )
        return SemanticStructureNode(kind="section", label="1", children=(child,))

    for prefix in ("9.", "9)", "1.2."):
        left, right = section("1", "Details"), section("2", f"{prefix} Details")
        neutral = build_semantic_support(left, right)
        finnish = build_semantic_support(left, right, ordinal_reader=fi_printed_ordinal_wording)
        assert neutral["aligned"]["children"][0]["match_basis"] != "content_anchor"
        assert finnish["aligned"]["children"][0]["match_basis"] == "content_anchor"


def test_fi_elisions_cut_banner_with_witness_of_pre_cut_wording() -> None:
    banner = to_ctsf(_unit("section", "3", _BANNER), wording_elisions=FI_CTSF_WORDING_ELISIONS)
    assert banner.normalized_text == "Uusi teksti tässä"
    assert ctsf_equal(
        banner,
        to_ctsf(_unit("section", "3", "Uusi teksti tässä."), wording_elisions=FI_CTSF_WORDING_ELISIONS),
    )
    witnesses = [e for e in banner.elisions if e.rule_id == FORMER_WORDING_RULE_ID]
    assert [w.witness for w in witnesses] == [ctsf_witness(_BANNER)]
    # The banner cut runs before the ordinal cut and before grammar normalization.
    assert [e.rule_id for e in banner.elisions] == [
        FORMER_WORDING_RULE_ID,
        "ctsf.text.grammar_normalization",
    ]


def test_fi_ordinal_elision_cuts_at_most_one_label_equal_prefix() -> None:
    mom = to_ctsf(_unit("subsection", "2", "2. 2) teksti"), wording_elisions=FI_CTSF_WORDING_ELISIONS)
    assert mom.normalized_text == "2) teksti"
    assert [e.rule_id for e in mom.elisions] == [MOMENTTI_ORDINAL_RULE_ID]
    item = to_ctsf(_unit("item", "3a", "3a) kohdan teksti"), wording_elisions=FI_CTSF_WORDING_ELISIONS)
    assert item.normalized_text == "kohdan teksti"
    assert [e.rule_id for e in item.elisions] == [DIGIT_ITEM_RENESTING_RULE_ID]
    # A leading number that is not the unit's own label is content.
    other = to_ctsf(_unit("subsection", "2", "1. tammikuuta"), wording_elisions=FI_CTSF_WORDING_ELISIONS)
    assert other.normalized_text == "1. tammikuuta"
    assert other.elisions == ()


def test_finlex_keeps_historical_ordinal_witness_order() -> None:
    for label, text, witnesses in (
        ("2", "2 a. teksti", [(MOMENTTI_ORDINAL_RULE_ID, "2 a. teksti")]),
        ("2b", "2b. teksti.", [("ctsf.text.grammar_normalization", "2b. teksti.")]),
        ("2", "2. 2. teksti.", [
            (MOMENTTI_ORDINAL_RULE_ID, "2. 2. teksti."),
            ("ctsf.text.grammar_normalization", "2. teksti."),
        ]),
    ):
        unit = _unit("subsection", label, text)
        projected = to_ctsf(unit, wording_elisions=FI_CTSF_WORDING_ELISIONS)
        assert projected.normalized_text == "teksti"
        assert [(e.rule_id, e.witness) for e in projected.elisions] == [
            (rule, ctsf_witness(before)) for rule, before in witnesses
        ]
        assert to_ctsf(unit).normalized_text.startswith("2")


def test_residual_report_bills_banner_only_without_fi_elisions() -> None:
    replay = _unit("section", "3", "Uusi teksti tässä.")
    oracle = _unit("section", "3", _BANNER)
    assert residual_set_report(replay, oracle).verdict["unknown"] == 1
    assert (
        residual_set_report(replay, oracle, wording_elisions=FI_CTSF_WORDING_ELISIONS).verdict[
            "unknown"
        ]
        == 0
    )


def _attribute(replay_text: str, oracle_text: str):
    replay = _unit("section", "3", replay_text)
    oracle = _unit("section", "3", oracle_text)
    diff = semantic_diff(replay, oracle)
    event = SemanticDiffEvent(
        kind="wording_text_changed",
        semantic_path=("section:3",),
        match_basis="exact_label",
        unit_kind="section",
        unit_label="3",
        left_text=replay_text,
        right_text=oracle_text,
    )
    comparison = StructuralSectionComparison(
        key="section:3",
        replay=replay,
        oracle=oracle,
        events=(event,),
        diff_kind=diff.kind,
        diff_summary=diff.summary,
        support={},
    )
    _row, events = attribute_fi_fi_comparisons(
        "synthetic/former-wording",
        {"section:3": comparison},
        coordinate=FiFiStateCoordinate(
            mode="official_consolidation", selector_mode="bench_comparable"
        ),
    )
    return events[0]


def test_fi_attribution_consumer_equates_banner_and_records_fi_witness() -> None:
    row = _attribute("Uusi teksti tässä.", _BANNER)
    assert row.section_ctsf_equal is True
    assert dict(row.ctsf_verdict)["unknown"] == 0
    assert FORMER_WORDING_RULE_ID in {e.rule_id for e in row.oracle_ctsf_elisions}


def test_fi_attribution_consumer_still_sees_a_real_wording_difference() -> None:
    row = _attribute("Uusi teksti tässä.", "Toinen teksti tässä. Aiempi sanamuoto kuuluu: x.")
    assert row.section_ctsf_equal is False
    assert dict(row.ctsf_verdict)["unknown"] == 1
