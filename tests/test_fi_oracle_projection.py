from __future__ import annotations

from lxml import etree

from lawvm.semantic.projection import semantic_structure_from_oracle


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
