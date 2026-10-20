from pathlib import Path

import pytest
from lxml import etree

from lawvm.corpus_store import resolve_farchive_path
from lawvm.finland.corrigendum_records import (
    load_oracle_override_records,
    load_oracle_override_report,
)
from lawvm.semantic.projection import semantic_structure_from_oracle

def test_fi_structural_projector_nests_lettered_roman_peer_tail() -> None:
    """A printed letter marker owns a contiguous flattened Roman tail."""

    import lawvm.finland.oracle_comparison  # noqa: F401

    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>12 §</num>
          <subsection>
            <num>2</num>
            <paragraph><num>2.</num><content><p>2. Ett fordon.</p></content></paragraph>
            <paragraph><num>2.</num><content><p>b) den uppfyller följande tre villkor:</p></content>
              <subparagraph><num>i)</num><content><p>första villkoret,</p></content></subparagraph>
              <subparagraph><num>ii)</num><content><p>andra villkoret,</p></content></subparagraph>
            </paragraph>
            <paragraph><num>iii)</num><content><p>tredje villkoret.</p></content></paragraph>
          </subsection>
        </section>
        """
    )

    projected = semantic_structure_from_oracle(node, jurisdiction="sv")
    assert projected is not None
    subsection = projected.children[0]
    owner = subsection.children[1]
    assert owner.kind == "item"
    assert owner.label == "b"
    assert [child.kind for child in owner.children] == ["subitem", "subitem", "subitem"]
    assert [child.label for child in owner.children] == ["i", "ii", "iii"]
    assert owner.facets[0].kind == "intro"
    assert owner.facets[0].text == "den uppfyller följande tre villkor:"
    assert [child.label for child in subsection.children] == ["2", "b"]
    assert (
        "ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:finlex_lettered_subitem_peer_v1"
        in projected.defects
    )


def _repeated_source_num_section() -> etree._Element:
    return etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>1 §</num>
          <subsection>
            <num>1</num>
            <paragraph eId="sec_1__subsec_1__para_1">
              <num>1.</num>
              <content><p>1. Första punkten.</p></content>
            </paragraph>
            <paragraph eId="sec_1__subsec_1__para_2">
              <num>1.</num>
              <content><p>2. Andra punkten.</p></content>
            </paragraph>
          </subsection>
        </section>
        """
    )


def test_fi_structural_projector_is_shared_by_sv_and_does_not_mutate_oracle() -> None:
    # Registration is frontend-owned, while both language keys deliberately
    # point to the same FI structural projector.
    import lawvm.finland.oracle_comparison  # noqa: F401

    node = _repeated_source_num_section()
    before = etree.tostring(node)

    sv = semantic_structure_from_oracle(node, jurisdiction="sv")
    # FI and SV are not rival structural parsers: this test exercises the SV
    # comparison key, which is registered to the FI projector.

    assert sv is not None
    assert etree.tostring(node) == before

    sv_items = sv.children[0].children
    assert [child.label for child in sv_items] == ["1", "2"]
    assert any(
        defect.startswith("ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:")
        for defect in sv.defects
    )


def test_fi_structural_projector_keeps_valid_explicit_labels_and_other_jurisdictions_raw() -> None:
    import lawvm.finland.oracle_comparison  # noqa: F401

    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>2 §</num>
          <subsection>
            <num>1 mom.</num>
            <paragraph><num>1.</num><content><p>Ens.</p></content></paragraph>
            <paragraph><num>2.</num><content><p>Två.</p></content></paragraph>
          </subsection>
        </section>
        """
    )

    projected = semantic_structure_from_oracle(node, jurisdiction="sv")
    untouched = semantic_structure_from_oracle(node, jurisdiction="other")

    assert projected is not None
    assert [child.label for child in projected.children[0].children] == ["1", "2"]
    assert not any(
        defect.startswith("ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:")
        for defect in projected.children[0].defects
    )
    assert untouched is not None
    assert [child.label for child in untouched.children[0].children] == ["1", "2"]


def test_finlex_transport_projection_recovers_dotted_groups_without_reparenting_xml() -> None:
    import lawvm.finland.oracle_comparison  # noqa: F401

    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>3 §</num>
          <subsection>
            <num>3</num>
            <paragraph><num>3</num><intro>3.1. Klassificering:</intro></paragraph>
            <paragraph><num>3</num><content><p>1.1. Första.</p></content></paragraph>
            <paragraph><num>3</num><content><p>1.2. Andra.</p></content></paragraph>
            <paragraph><num>3</num><intro>3.2. Bedömning:</intro>
              <subparagraph><num>3</num><content><p>2.1. Ett.</p></content></subparagraph>
              <subparagraph><num>3</num><content><p>2.2. Två.</p></content></subparagraph>
            </paragraph>
          </subsection>
        </section>
        """
    )
    before = etree.tostring(node)

    projected = semantic_structure_from_oracle(node, jurisdiction="sv")

    assert projected is not None
    subsection = projected.children[0]
    assert [child.label for child in subsection.children] == ["1", "2"]
    first, second = subsection.children
    assert first.facets[0].text == "3.1. Klassificering:"
    assert [child.label for child in first.children] == ["1", "2"]
    assert second.facets[0].text == "3. Bedömning:"
    assert [child.label for child in second.children] == ["1", "2"]
    assert etree.tostring(node) == before
    assert any(
        defect.startswith("ORACLE_STRUCTURAL_TRANSPORT_NORMALIZED:")
        for defect in projected.defects
    )


def test_finlex_transport_projection_keeps_dotted_peer_when_following_item_proves_gap() -> None:
    """A 6.3 list paragraph is a peer when an explicit 6.4 follows it."""
    import lawvm.finland.oracle_comparison  # noqa: F401

    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>1 §</num>
          <subsection eId="sec_1__subsec_6">
            <num>6</num>
            <paragraph eId="sec_1__subsec_6__para_6v20030101">
              <num>6.</num><content><p>1. Första.</p></content>
            </paragraph>
            <paragraph eId="sec_1__subsec_6__para_6">
              <num>6.</num><content><p>2. Andra.</p></content>
            </paragraph>
            <paragraph eId="sec_1__subsec_6__para_6_2">
              <intro><p>6.3. Återkallande kan ske:</p></intro>
              <subparagraph><content><p>– första skälet.</p></content></subparagraph>
            </paragraph>
            <paragraph eId="sec_1__subsec_6__para_6_3">
              <num>6.</num><content><p>4. Fjärde.</p></content>
            </paragraph>
          </subsection>
        </section>
        """
    )
    before = etree.tostring(node)

    projected = semantic_structure_from_oracle(node, jurisdiction="sv")

    assert projected is not None
    subsection = projected.children[0]
    assert [child.label for child in subsection.children] == ["1", "2", "3", "4"]
    assert subsection.children[2].facets[0].text == "6.3. Återkallande kan ske:"
    assert len(subsection.children[2].children) == 1
    assert any(
        defect.endswith("finlex_dotted_peer_v1") for defect in projected.defects
    )
    assert etree.tostring(node) == before


def test_finlex_transport_projection_folds_detached_lettered_subsection_run() -> None:
    """Adjacent printed ordinals prove an empty sibling is transport only."""

    import lawvm.finland.oracle_comparison  # noqa: F401

    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>63 §</num>
          <subsection>
            <num>3</num>
            <content><p>3. Lead-in with the following conditions:</p></content>
          </subsection>
          <subsection>
            <num>4</num>
            <paragraph><num>a)</num><content><p>first condition,</p></content></paragraph>
            <paragraph><num>b)</num><content><p>second condition.</p></content></paragraph>
          </subsection>
          <subsection>
            <num>5</num>
            <content><p>4. Final subsection.</p></content>
          </subsection>
        </section>
        """
    )

    projected = semantic_structure_from_oracle(node, jurisdiction="sv")

    assert projected is not None
    assert [child.label for child in projected.children] == ["3", "4"]
    assert [child.label for child in projected.children[0].children] == ["a", "b"]
    assert projected.children[1].label_basis == "transport_recovery"
    assert any(
        defect.endswith("finlex_sibling_lettered_subsection_v1")
        for defect in projected.defects
    )


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="Finlex corpus is not available",
)
def test_real_sv_1992_1256_section_63_projects_lettered_run_under_subsection_3() -> None:
    """The 1992/1256 Swedish oracle transport defect stays comparison-only."""

    from lawvm.tools import bench
    from lawvm.tools.section_keys import extract_oracle_sections

    import lawvm.finland.oracle_comparison  # noqa: F401

    root = bench._bench_oracle_tree("1992/1256", lang="sv")
    assert root is not None
    section = extract_oracle_sections(root)["chapter:6/section:63"]
    projected = semantic_structure_from_oracle(section, jurisdiction="sv")

    assert projected is not None
    assert [child.label for child in projected.children] == ["1", "2", "3", "4"]
    assert [child.label for child in projected.children[2].children] == ["a", "b", "c", "d"]
    assert projected.children[3].text.startswith("4.")


def _oracle_override_row(rule_id: str = "FINLAND.ORACLE.TEST") -> dict[str, object]:
    return {
        "rule_id": rule_id,
        "statute_id": "301/2004",
        "target_address": "chapter:4/section:20",
        "override_kind": "stale_editorial",
        "source_witness": {"kind": "later_corrigendum"},
        "evidence_summary": "reviewed comparison-only witness",
        "strict_mode": "block",
        "verified_at": "2026-08-15",
    }


def _write_oracle_overrides(path: Path, value: object) -> None:
    import yaml

    path.write_text(yaml.safe_dump(value, sort_keys=False), encoding="utf-8")


def test_oracle_override_loader_has_typed_total_accounting(tmp_path: Path) -> None:
    path = tmp_path / "overrides.yaml"
    _write_oracle_overrides(path, [_oracle_override_row()])

    report = load_oracle_override_report(path)

    assert report.complete
    assert report.accepted_count == 1
    assert report.accepted_records[0]["source_witness"]["kind"] == "later_corrigendum"
    assert load_oracle_override_records(path) == [_oracle_override_row()]


def test_oracle_override_loader_preserves_rejections_and_refuses_precedence(
    tmp_path: Path,
) -> None:
    path = tmp_path / "overrides.yaml"
    _write_oracle_overrides(
        path,
        [_oracle_override_row(), _oracle_override_row(), {"statute_id": "301/2004"}, "bad"],
    )

    report = load_oracle_override_report(path)

    assert report.raw_count == 4
    assert report.accepted_count == 1
    assert [row.reason_code for row in report.rejections] == [
        "duplicate_subject",
        "required_field",
        "entry_not_mapping",
    ]
    with pytest.raises(ValueError, match="oracle override load rejected"):
        load_oracle_override_records(path)


def test_missing_oracle_override_file_is_empty_complete_report(tmp_path: Path) -> None:
    report = load_oracle_override_report(tmp_path / "missing.yaml")
    assert report.complete
    assert report.accepted_records == ()
