import datetime as dt
import hashlib
import json

import pytest
from lxml import etree

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.expression_account import LanguageTag
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_payload_lookup import _find_muutos_ir
from lawvm.finland.body_coverage import BodyCoveragePayloadRef, extract_body_coverage
from lawvm.finland.body_pairing import (
    build_observed_body_inventory,
    build_observed_body_inventory_with_wrapper_facts,
)
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.effective_date_authority import (
    qualify_fixed_entry_into_force_authority,
)
from lawvm.finland.ops import OpType, AmendmentOp
from lawvm.finland.target_selector_codec import TargetSelectorCodecV1
from lawvm.finland.source_model import (
    AmendmentSourceModel,
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR,
    SourceMetadataSeed,
    strip_expression_payload_projection_markers,
)
from lawvm.finland.target_selector_facades import fi_chapter_target, fi_section_target
import lawvm.finland.source_model as source_model_module
from lawvm.finland.source_structure_artifact import (
    FiSourceStructureArtifactCodec,
    FiSourceStructureArtifactV0,
)
from lawvm.finland.source_language import (
    FI_SOURCE_EXPRESSION_LANGUAGE_PATH,
    FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID,
    FI_TARGET_VERSION_BINDING_RULE_ID,
    FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID,
    TargetVersionLanguage,
    language_admission_source_witness,
    source_expression_language,
    source_expression_language_witness,
)
from lawvm.finland.statute import ReplayState

def _tree() -> etree._Element:
    return etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <part>
                <num>V osa</num>
                <chapter>
                  <num>2 luku</num>
                  <heading>Luvun otsikko</heading>
                  <crossHeading>V osa</crossHeading>
                  <section>
                    <num>5 \xc2\xa7</num>
                    <heading>Pykalan otsikko</heading>
                    <subsection>
                      <num>1 mom.</num>
                      <content>Uusi teksti.</content>
                    </subsection>
                  </section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    (
        ("fin", TargetVersionLanguage.FINNISH),
        ("swe", TargetVersionLanguage.SWEDISH),
    ),
)
def test_source_expression_language_reads_unique_direct_act_metadata(
    language: str,
    expected: TargetVersionLanguage,
) -> None:
    root = etree.fromstring(
        b"<akomaNtoso><act><meta><identification><FRBRExpression>"
        + f'<FRBRlanguage language="{language}"/>'.encode()
        + b"</FRBRExpression></identification></meta><body/></act></akomaNtoso>"
    )

    assert source_expression_language(root) is expected
    witness = source_expression_language_witness(root)
    assert witness is not None
    assert witness.language is expected
    assert witness.rule_id == FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID
    assert witness.attribute_value == language
    assert (
        witness.source_path
        == "act/meta/identification/FRBRExpression/FRBRlanguage"
    )
    assert witness.attribute_name == "language"
    assert witness.to_dict()["language"] == expected.value


@pytest.mark.parametrize(
    "source",
    (
        b"<akomaNtoso><act><body/></act></akomaNtoso>",
        b"<akomaNtoso><act><meta><identification><FRBRExpression>"
        b'<FRBRlanguage language="deu"/>'
        b"</FRBRExpression></identification></meta><body/></act></akomaNtoso>",
        b"<akomaNtoso><act/><act/></akomaNtoso>",
    ),
)
def test_source_expression_language_stays_unresolved_for_unowned_shapes(
    source: bytes,
) -> None:
    assert (
        source_expression_language(etree.fromstring(source))
        is TargetVersionLanguage.UNSPECIFIED
    )


@pytest.mark.parametrize(
    ("field", "forged_value"),
    (
        ("source_path", "forged/path"),
        ("source_rule", "forged.rule"),
        ("admission_rule", "forged.admission"),
    ),
)
def test_language_admission_source_witness_rejects_forged_provenance(
    field: str,
    forged_value: str,
) -> None:
    language_row = {
        "language": "fin",
        "rule_id": FI_SOURCE_EXPRESSION_LANGUAGE_RULE_ID,
        "source_path": FI_SOURCE_EXPRESSION_LANGUAGE_PATH,
        "attribute_name": "language",
        "attribute_value": "fin",
    }
    detail = {
        "rule_id": FI_TARGET_VERSION_LANGUAGE_ADMISSION_RULE_ID,
        "source_language_witness": language_row,
        "candidate_bindings": (
            {
                "cited_statute_id": "2012/372",
                "language": "swe",
                "rule_id": FI_TARGET_VERSION_BINDING_RULE_ID,
                "source_span": (8, 15),
            },
            {
                "cited_statute_id": "2015/1688",
                "language": "fin",
                "rule_id": FI_TARGET_VERSION_BINDING_RULE_ID,
                "source_span": (16, 20),
            },
        ),
        "selected_statute_id": "2015/1688",
        "subject_path": (("section", "3"),),
        "subject_special": None,
        "subject_ordinals": (),
        "subject_root": None,
    }
    if field == "source_path":
        language_row["source_path"] = forged_value
    elif field == "source_rule":
        language_row["rule_id"] = forged_value
    else:
        detail["rule_id"] = forged_value
    finding = Finding(
        kind="ELAB.TARGET_VERSION_SELECTOR_LANGUAGE_ADMITTED",
        role="observation",
        stage="frontend_compile",
        detail=detail,
        source_statute="synthetic/1",
        blocking=False,
    )

    with pytest.raises(ValueError):
        language_admission_source_witness(finding)


def _inventory_projection(inventory):
    return tuple(
        (
            unit.unit_id,
            unit.kind,
            unit.label,
            unit.chapter_label,
            unit.part_label,
        )
        for unit in inventory
    )


def _coverage_projection(units):
    return tuple(
        (
            unit.unit_id,
            unit.kind,
            unit.observed_label,
            unit.parent_label,
            unit.tags,
        )
        for unit in units
    )


def test_source_model_caches_body_inventory_and_coverage() -> None:
    tree = _tree()
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    inventory = model.observed_body_inventory()
    coverage = model.body_coverage_units()

    assert inventory is model.observed_body_inventory()
    assert coverage is model.body_coverage_units()
    assert _inventory_projection(inventory) == _inventory_projection(
        build_observed_body_inventory(tree)
    )
    assert _coverage_projection(coverage) == _coverage_projection(
        extract_body_coverage(tree)
    )


def test_source_model_reuses_model_local_orphan_body_view_across_indexes_with_payload_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <section><num>5 &#xA7;</num><content>body</content></section>
          <subsection><num>1 mom.</num><content>continuation</content></subsection>
        </body></act></akomaNtoso>
        """
    )
    original = source_model_module._body_with_orphan_subsections_attached
    calls: list[etree._Element] = []

    def counted(body: etree._Element) -> etree._Element:
        calls.append(body)
        return original(body)

    monkeypatch.setattr(
        source_model_module,
        "_body_with_orphan_subsections_attached",
        counted,
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/orphan")

    wrapper_index = model._body_section_wrapper_index()
    inventory = model.observed_body_inventory()
    payload_index = model._source_payload_ir_index()

    assert len(calls) == 1
    assert model._payload_body_with_orphans() is model._payload_body_with_orphans()
    assert wrapper_index.section_scopes_by_label["5"] == frozenset({(None, None)})
    assert any(unit.unit_id == "section:5" for unit in inventory)
    assert "section:5" in payload_index.observed_entries_by_unit_id
    assert not tree.xpath(
        './/*[local-name()="section"]/*[local-name()="subsection"]'
    )


def test_source_model_wrapper_projection_cache_is_content_addressed() -> None:
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/1",
        source_bytes=raw,
    )
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/1",
        source_bytes=raw,
    )

    first_index = first._body_section_wrapper_index()
    second_index = second._body_section_wrapper_index()

    assert first_index is second_index
    assert second.body_section_wrapper_scope("5") == ("5", "2")

    changed = raw.replace(b"2 luku", b"3 luku")
    changed_model = AmendmentSourceModel.from_tree(
        etree.fromstring(changed),
        source_ref="same-name/1",
        source_bytes=changed,
    )
    assert changed_model._body_section_wrapper_index() is not first_index
    assert changed_model.body_section_wrapper_scope("5") == ("5", "3")
    source_model_module.clear_source_model_caches()


def test_source_structure_artifact_is_detached_and_round_trips() -> None:
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    combined = build_observed_body_inventory_with_wrapper_facts(
        etree.fromstring(raw),
        include_non_section_source_text=False,
        include_section_source_text=False,
    )
    artifact = FiSourceStructureArtifactV0.from_inventory(
        source_sha256=f"sha256:{hashlib.sha256(raw).hexdigest()}",
        inventory=combined,
    )

    restored = FiSourceStructureArtifactV0.from_bytes(artifact.canonical_bytes())
    assert restored == artifact
    assert restored.to_inventory_with_wrapper_facts() == combined
    assert all(
        unit.source_text == ""
        for unit in restored.to_inventory_with_wrapper_facts().inventory
    )
    codec = FiSourceStructureArtifactCodec()
    assert codec.decode(codec.encode(artifact)) == artifact
    codec.validate(artifact)
    source_model_module.clear_source_model_caches()


def test_source_structure_artifact_rejects_dropped_source_text() -> None:
    raw = etree.tostring(_tree())
    with pytest.raises(ValueError, match="cannot discard observed source text"):
        FiSourceStructureArtifactV0.from_inventory(
            source_sha256=f"sha256:{hashlib.sha256(raw).hexdigest()}",
            inventory=build_observed_body_inventory_with_wrapper_facts(
                etree.fromstring(raw),
                include_non_section_source_text=False,
            ),
        )


def test_source_structure_artifact_rejects_unknown_and_noncanonical_wire() -> None:
    raw = etree.tostring(_tree())
    artifact = FiSourceStructureArtifactV0.from_inventory(
        source_sha256=f"sha256:{hashlib.sha256(raw).hexdigest()}",
        inventory=build_observed_body_inventory_with_wrapper_facts(
            etree.fromstring(raw),
            include_non_section_source_text=False,
            include_section_source_text=False,
        ),
    )
    wire = dict(artifact.to_wire())
    wire["unexpected"] = True
    with pytest.raises(ValueError, match="fields do not match"):
        FiSourceStructureArtifactV0.from_bytes(
            json.dumps(wire, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )

    noncanonical = json.dumps(artifact.to_wire()).encode("utf-8")
    with pytest.raises(ValueError, match="canonical"):
        FiSourceStructureArtifactV0.from_bytes(noncanonical)


def test_source_model_wrapper_index_uses_structure_layer_without_text_walk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.body_pairing as body_pairing_module

    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    original_direct_text = body_pairing_module._direct_text
    calls = 0

    def counted_direct_text(element: etree._Element) -> str:
        nonlocal calls
        calls += 1
        return original_direct_text(element)

    monkeypatch.setattr(body_pairing_module, "_direct_text", counted_direct_text)
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="structure-only/1",
        source_bytes=raw,
    )

    wrapper_index = model.body_structure_wrapper_index()
    assert wrapper_index.section_chapters_by_label["5"] == frozenset({"2"})
    assert calls == 0
    assert model._observed_body_inventory is None
    assert len(source_model_module._source_body_structure_cache) == 1

    inventory = model.observed_body_inventory()
    assert calls > 0
    assert any(unit.source_text for unit in inventory if unit.kind == "section")
    source_model_module.clear_source_model_caches()


def test_source_model_body_inventory_cache_is_detached_from_root_lifetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Identical source bytes share root-free body facts until detached teardown."""
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    original_builder = source_model_module.build_observed_body_inventory_with_wrapper_facts
    build_calls = 0

    def counted_builder(
        tree: etree._Element,
        *,
        include_non_section_source_text: bool = True,
        _body_view: etree._Element | None = None,
    ) -> source_model_module.ObservedBodyInventoryWithWrapperFacts:
        nonlocal build_calls
        build_calls += 1
        return original_builder(
            tree,
            include_non_section_source_text=include_non_section_source_text,
            _body_view=_body_view,
        )

    monkeypatch.setattr(
        source_model_module,
        "build_observed_body_inventory_with_wrapper_facts",
        counted_builder,
    )
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/inventory",
        source_bytes=raw,
    )
    first_inventory = first.observed_body_inventory()
    first_index = first._body_inventory_index()

    source_model_module.clear_source_model_root_caches()
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/inventory",
        source_bytes=raw,
    )
    assert second.observed_body_inventory() is first_inventory
    assert second._body_inventory_index() is first_index
    assert build_calls == 1

    source_model_module.clear_source_model_detached_caches()
    third = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/inventory",
        source_bytes=raw,
    )
    assert third.observed_body_inventory() is not first_inventory
    assert third._body_inventory_index() is not first_index
    assert build_calls == 2
    source_model_module.clear_source_model_caches()


def test_source_model_payload_ir_cache_reuses_only_detached_content_projection_with_detached_cleanup() -> None:
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/payload",
        source_bytes=raw,
    )
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="different-name/payload",
        source_bytes=raw,
    )
    third = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="third-name/payload",
        source_bytes=raw,
    )

    first_lookup = first.lookup_payload_ir("section", "5", target_part="5")
    second_lookup = second.lookup_payload_ir("section", "5", target_part="5")
    third_lookup = third.lookup_payload_ir("section", "5", target_part="5")

    assert first_lookup.lookup_status == "unique"
    assert second_lookup.lookup_status == "unique"
    assert third_lookup.lookup_status == "unique"
    assert first_lookup.payload_ir is not second_lookup.payload_ir
    assert second_lookup.payload_ir is third_lookup.payload_ir
    assert second_lookup.cross_heading_ir is third_lookup.cross_heading_ir
    assert all(
        type(entry).__name__ != "_SourcePayloadIrEntry"
        for entry in source_model_module._source_payload_ir_entry_cache.values()
    )

    cached_entries = tuple(source_model_module._source_payload_ir_entry_cache.items())
    source_model_module.clear_source_model_root_caches()
    assert tuple(source_model_module._source_payload_ir_entry_cache.items()) == cached_entries
    source_model_module.clear_source_model_detached_caches()
    assert not source_model_module._source_payload_ir_entry_cache

    fourth = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/payload",
        source_bytes=raw,
    )
    fourth_lookup = fourth.lookup_payload_ir("section", "5", target_part="5")
    assert fourth_lookup.payload_ir is not second_lookup.payload_ir
    source_model_module.clear_source_model_caches()


def test_source_model_metadata_surface_cache_is_content_addressed_with_detached_cleanup() -> None:
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/metadata",
        source_bytes=raw,
    )
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/metadata",
        source_bytes=raw,
    )

    assert first.metadata_surface() is second.metadata_surface()

    different_source = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="different-name/metadata",
        source_bytes=raw,
    )
    assert different_source.metadata_surface() is not first.metadata_surface()
    source_model_module.clear_source_model_caches()


def test_source_model_metadata_surface_cache_is_detached_from_root_lifetime() -> None:
    source_model_module.clear_source_model_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/metadata",
        source_bytes=raw,
    )
    first_surface = first.metadata_surface()

    source_model_module.clear_source_model_root_caches()
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/metadata",
        source_bytes=raw,
    )
    assert second.metadata_surface() is first_surface

    source_model_module.clear_source_model_detached_caches()
    third = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="detached/metadata",
        source_bytes=raw,
    )
    assert third.metadata_surface() is not first_surface
    source_model_module.clear_source_model_caches()


def test_expression_projection_marker_strip_preserves_unmarked_subtrees() -> None:
    unmarked_leaf = IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="same")
    unmarked_root = IRNode(
        kind=IRNodeKind.BODY,
        children=(unmarked_leaf,),
    )

    assert strip_expression_payload_projection_markers(unmarked_root) is unmarked_root
    assert unmarked_root.children[0] is unmarked_leaf

    marked_leaf = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="2",
        text="project",
        attrs={EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR: "rule"},
    )
    sibling = IRNode(kind=IRNodeKind.SUBSECTION, label="3", text="keep")
    marked_root = IRNode(
        kind=IRNodeKind.BODY,
        children=(marked_leaf, sibling),
    )
    projected = strip_expression_payload_projection_markers(marked_root)

    assert projected is not marked_root
    assert projected.children[0] is not marked_leaf
    assert (
        EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR
        not in projected.children[0].attrs
    )
    assert projected.children[1] is sibling


def test_source_model_inventory_keeps_section_text_but_not_container_text() -> None:
    model = AmendmentSourceModel.from_tree(_tree(), source_ref="2000/1")

    inventory = model.observed_body_inventory()
    section = next(unit for unit in inventory if unit.kind == "section")
    chapter = next(unit for unit in inventory if unit.kind == "chapter")
    part = next(unit for unit in inventory if unit.kind == "part")

    assert "Uusi teksti." in section.source_text
    assert chapter.source_text == ""
    assert part.source_text == ""


def test_source_model_reuses_model_local_orphan_body_view_across_indexes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <section><num>5 &#xA7;</num><content>body</content></section>
          <subsection><num>1 mom.</num><content>continuation</content></subsection>
        </body></act></akomaNtoso>
        """
    )
    original = source_model_module._body_with_orphan_subsections_attached
    calls: list[etree._Element] = []

    def counted(body: etree._Element) -> etree._Element:
        calls.append(body)
        return original(body)

    monkeypatch.setattr(
        source_model_module,
        "_body_with_orphan_subsections_attached",
        counted,
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/orphan")

    inventory = model.observed_body_inventory()
    payload_lookup = model.lookup_payload_ir("section", "5")

    assert len(calls) == 1
    assert model._payload_body_with_orphans() is model._payload_body_with_orphans()
    assert any(unit.unit_id == "section:5" for unit in inventory)
    assert payload_lookup.lookup_status == "unique"
    assert payload_lookup.payload_ir is not None
    assert not tree.xpath(
        './/*[local-name()="section"]/*[local-name()="subsection"]'
    )


def test_source_model_payload_ir_cache_reuses_only_detached_content_projection() -> None:
    source_model_module.clear_source_model_detached_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/payload",
        source_bytes=raw,
    )
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="different-name/payload",
        source_bytes=raw,
    )
    third = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="third-name/payload",
        source_bytes=raw,
    )

    first_lookup = first.lookup_payload_ir("section", "5", target_part="5")
    second_lookup = second.lookup_payload_ir("section", "5", target_part="5")
    third_lookup = third.lookup_payload_ir("section", "5", target_part="5")

    assert first_lookup.lookup_status == "unique"
    assert second_lookup.lookup_status == "unique"
    assert third_lookup.lookup_status == "unique"
    # The first model intentionally follows the incumbent lazy path.  The
    # repeated artifact models share only the detached immutable IR result.
    assert first_lookup.payload_ir is not second_lookup.payload_ir
    assert second_lookup.payload_ir is third_lookup.payload_ir
    assert all(
        type(entry).__name__ != "_SourcePayloadIrEntry"
        for entry in source_model_module._source_payload_ir_entry_cache.values()
    )

    cached_entries = tuple(source_model_module._source_payload_ir_entry_cache.items())
    source_model_module.clear_source_model_detached_caches()
    assert not source_model_module._source_payload_ir_entry_cache
    assert cached_entries


def test_source_model_metadata_surface_cache_is_content_addressed() -> None:
    source_model_module.clear_source_model_detached_caches()
    raw = etree.tostring(_tree())
    first = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/metadata",
        source_bytes=raw,
    )
    second = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="same-name/metadata",
        source_bytes=raw,
    )

    assert first.metadata_surface() is second.metadata_surface()

    different_source = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="different-name/metadata",
        source_bytes=raw,
    )
    assert different_source.metadata_surface() is not first.metadata_surface()
    source_model_module.clear_source_model_detached_caches()


def test_source_model_detects_eid_free_body_sections() -> None:
    no_eid = AmendmentSourceModel.from_tree(
        etree.fromstring(
            b"<akomaNtoso><act><body><section><num>1 \xc2\xa7</num></section></body></act></akomaNtoso>"
        )
    )
    with_eid = AmendmentSourceModel.from_tree(
        etree.fromstring(
            b'<akomaNtoso><act><body><section eId="sec_1"><num>1 \xc2\xa7</num></section></body></act></akomaNtoso>'
        )
    )
    no_sections = AmendmentSourceModel.from_tree(
        etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>")
    )

    assert no_eid.has_eid_free_body_sections()
    assert not with_eid.has_eid_free_body_sections()
    assert not no_sections.has_eid_free_body_sections()


def test_source_model_body_scope_queries_use_observed_inventory() -> None:
    tree = _tree()
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    assert model.body_section_scope("5") == ("5", None)
    assert model.body_section_wrapper_scope("5") == ("5", "2")
    assert model.body_section_chapter("5") is None
    assert not model.body_carries_whole_section("5")
    assert model.body_carries_whole_section("5", target_part="5")
    assert model.unique_body_section_chapter("5") == "2"
    assert model.unique_body_section_chapter("5", target_part="5") == "2"
    assert model.unique_body_section_chapter("5", target_part="6") is None
    assert model.body_has_section("5")
    assert model.body_has_section("5", target_part="5")
    assert not model.body_has_section("5", target_chapter="2")
    assert model.first_body_section_chapter("5") is None
    assert model.body_has_real_chapter_container("2")
    assert not model.body_has_pseudo_chapter_marker("2")


def test_source_model_inventory_and_wrapper_scope_share_one_typed_walk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production model must not fall back to a second XML wrapper walk."""

    def fail_if_called(_tree: etree._Element) -> object:
        raise AssertionError("legacy standalone wrapper walk was called")

    monkeypatch.setattr(
        source_model_module,
        "_source_body_section_wrapper_index",
        fail_if_called,
    )
    model = AmendmentSourceModel.from_tree(_tree(), source_ref="2000/1")

    assert model.body_section_wrapper_scope("5") == ("5", "2")
    assert any(unit.label == "5" for unit in model.observed_body_inventory())


def test_source_model_wrapper_scope_reuses_typed_positive_and_negative_results() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <part><num>V osa</num><chapter><num>2 luku</num>
            <section><num>5 \xc2\xa7</num></section>
          </chapter></part>
        </body></act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="synthetic/cache")

    unique = model.body_section_lookup("5", target_chapter="2", target_part="5")
    assert unique is model.body_section_lookup(
        "5",
        target_chapter="2",
        target_part="5",
    )
    missing = model.body_section_lookup("6", target_chapter="2", target_part="5")
    assert missing is model.body_section_lookup(
        "6",
        target_chapter="2",
        target_part="5",
    )
    assert model.body_section_scope("5") == model.body_section_scope("5")
    assert model.body_section_wrapper_scope("5", target_chapter="2", target_part="5") == (
        "5",
        "2",
    )
    assert model.body_section_wrapper_scope("5", target_chapter="2", target_part="6") is None
    assert len(model._body_lookup_cache) == 2
    assert len(model._body_section_scope_cache) == 1
    assert len(model._body_section_wrapper_scope_cache) == 2


def test_source_model_reuses_real_chapter_section_label_results() -> None:
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(
            b"<akomaNtoso><act><body>"
            b"<chapter><num>2 luku</num>"
            b"<section><num>5 \xc2\xa7</num></section>"
            b"</chapter></body></act></akomaNtoso>"
        ),
        source_ref="synthetic/chapter-label-cache",
    )

    first = model.body_real_chapter_section_labels("2")
    alias = model.body_real_chapter_section_labels("2 luku")
    missing = model.body_real_chapter_section_labels("9")

    assert first == alias == ("5",)
    assert alias is first
    assert missing == ()
    assert model._body_real_chapter_section_labels_cache == {
        "2": ("5",),
        "9": (),
    }


def test_source_model_wrapper_scope_walk_keeps_nearest_malformed_wrapper() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <part><num>V osa</num><chapter><num>2 luku</num>
            <section><num>1 &#xA7;</num></section>
            <chapter><section><num>2 &#xA7;</num></section></chapter>
            <part><section><num>3 &#xA7;</num></section></part>
          </chapter></part>
          <section><num>4 &#xA7;</num></section>
        </body></act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="synthetic/1")

    # The nearest nested wrappers own the lookup, even when their number is
    # absent.  Falling back to the valid outer wrappers would invent scope.
    assert model.body_section_wrapper_scope("1") == ("5", "2")
    assert model.body_section_wrapper_scope("2") == ("5", None)
    assert model.body_section_wrapper_scope("3") == (None, "2")
    assert model.body_section_wrapper_scope("4") == (None, None)


def test_source_model_body_lookup_returns_typed_verdicts() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter><num>1 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
              <chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    ambiguous = model.body_section_lookup("5")
    assert ambiguous.lookup_status == "ambiguous"
    assert ambiguous.unique_unit is None
    assert tuple(unit.chapter_label for unit in ambiguous.candidates) == ("1", "2")
    assert model.body_section_wrapper_scope("5") is None
    assert model.body_section_wrapper_scope("5", target_chapter="2") == (None, "2")
    assert model.body_section_wrapper_scope("5", target_chapter="3") is None
    assert model.first_body_section_chapter("5") == "1"

    unique = model.body_section_lookup("5", target_chapter="2")
    assert unique.lookup_status == "unique"
    assert unique.unique_unit is not None
    assert unique.unique_unit.chapter_label == "2"

    missing = model.body_section_lookup("6")
    assert missing.lookup_status == "missing"
    assert missing.candidates == ()


def test_source_model_body_lookup_reuses_typed_positive_and_negative_results() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso><act><body>
          <chapter><num>1 luku</num><section><num>5 &#xA7;</num></section></chapter>
        </body></act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    unique = model.body_section_lookup("5", target_chapter="1")
    missing = model.body_section_lookup("6", target_chapter="1")

    assert unique is model.body_section_lookup("5", target_chapter="1")
    assert missing is model.body_section_lookup("6", target_chapter="1")


def test_source_model_has_source_node_uses_typed_body_lookup() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter><num>1 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
              <chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    assert model.has_source_node("section", "5")
    assert model.has_source_node("section", "5", target_chapter="2")
    assert not model.has_source_node("section", "6")
    assert model.has_source_node("chapter", "1")
    assert not model.has_source_node("chapter", "3")


def test_source_model_has_source_node_preserves_single_unlabeled_section_payload() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section><content><p>Unnumbered payload.</p></content></section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    assert model.has_single_unlabeled_section_payload()
    assert model.has_source_node("section", "5")


def test_source_model_has_source_node_rejects_multiple_or_unusable_unlabeled_sections() -> None:
    two_unlabeled = AmendmentSourceModel.from_tree(
        etree.fromstring(
            b"""
            <akomaNtoso>
              <act>
                <body>
                  <section><content><p>One.</p></content></section>
                  <section><content><p>Two.</p></content></section>
                </body>
              </act>
            </akomaNtoso>
            """
        )
    )
    unusable_num = AmendmentSourceModel.from_tree(
        etree.fromstring(
            b"""
            <akomaNtoso>
              <act>
                <body>
                  <section><num>ei pykala</num><content><p>Text.</p></content></section>
                </body>
              </act>
            </akomaNtoso>
            """
        )
    )

    assert not two_unlabeled.has_single_unlabeled_section_payload()
    assert not two_unlabeled.has_source_node("section", "5")
    assert not unusable_num.has_single_unlabeled_section_payload()
    assert not unusable_num.has_source_node("section", "5")


def test_source_model_scoped_body_chapter_requires_unique_inventory_match() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <part><num>1 osa</num><chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter></part>
              <part><num>2 osa</num><chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter></part>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    assert (
        model.source_body_chapter_for_scoped_section_target(
            target_norm="5",
            target_chapter="2",
            target_part="1",
        )
        == "2"
    )
    assert (
        model.source_body_chapter_for_scoped_section_target(
            target_norm="5",
            target_chapter="2",
            target_part=None,
        )
        is None
    )


def test_source_model_detects_pseudo_chapter_markers() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section>
                <num>6 a luku</num>
                <section><num>25 \xc2\xa7</num><content><p>Text.</p></content></section>
              </section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/1")

    assert model.body_section_scope("25") == (None, "6a")
    assert model.body_has_pseudo_chapter_marker("6a")
    assert not model.body_has_real_chapter_container("6a")


def test_source_model_preserves_coverage_ignored_units_side_channel() -> None:
    tree = etree.fromstring(b"<akomaNtoso><act><body><section/></body></act></akomaNtoso>")
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/2")

    ignored_first = []
    ignored_second = []

    assert model.body_coverage_units(ignored_units_out=ignored_first) == ()
    assert model.body_coverage_units(ignored_units_out=ignored_second) == ()
    assert [ignored.reason for ignored in ignored_first] == ["missing_num"]
    assert [ignored.reason for ignored in ignored_second] == ["missing_num"]


def test_source_model_exposes_metadata_surfaces() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <meta>
              <identification>
                <FRBRWork>
                  <FRBRdate name="dateIssued" date="2020-01-02"/>
                </FRBRWork>
              </identification>
              <lifecycle>
                <eventRef>
                  <dateEntryIntoForce date="2020-03-04"/>
                </eventRef>
              </lifecycle>
            </meta>
            <preface><longTitle><docTitle>Testilaki</docTitle></longTitle></preface>
            <body/>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2020/1")

    assert model.title() == "Testilaki"
    assert model.issue_date() == dt.date(2020, 1, 2)
    assert model.effective_date() == dt.date(2020, 3, 4)
    assert model.effective_date_with_step() == (dt.date(2020, 3, 4), "metadata")
    assert model.expiry_date() is None
    metadata = model.amendment_tree_metadata("2020/1")
    assert metadata is model.amendment_tree_metadata("2020/1")
    assert metadata.source_title == "Testilaki"
    assert metadata.source_issue_date == dt.date(2020, 1, 2)
    assert metadata.effective_date == dt.date(2020, 3, 4)
    assert metadata.expiry_date is None


def test_source_model_metadata_surface_caches_xml_adapter_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(b"<akomaNtoso><act><body>Teksti</body></act></akomaNtoso>")
    model = AmendmentSourceModel.from_tree(tree, source_ref="2020/2")
    calls = {
        "title": 0,
        "issue": 0,
        "effective": 0,
        "expiry": 0,
        "provision_overrides": 0,
        "section_overrides": 0,
    }

    import lawvm.finland.frontend_compile as frontend_compile
    import lawvm.finland.metadata as metadata

    def fake_title(_tree: etree._Element) -> str:
        calls["title"] += 1
        return "Cached title"

    def fake_issue(_tree: etree._Element) -> dt.date:
        calls["issue"] += 1
        return dt.date(2020, 1, 2)

    def fake_effective(
        _tree: etree._Element,
        *,
        precomputed_issue_date: dt.date | None = None,
    ) -> tuple[dt.date, str]:
        assert precomputed_issue_date == dt.date(2020, 1, 2)
        calls["effective"] += 1
        return dt.date(2020, 3, 4), "test-step"

    def fake_expiry(_tree: etree._Element, *, raw_text: str | None = None) -> dt.date:
        assert raw_text == "Teksti"
        calls["expiry"] += 1
        return dt.date(2020, 12, 31)

    def fake_provision_overrides(
        _tree: etree._Element,
        _amendment_id: str,
        *,
        raw_text: str | None = None,
    ) -> tuple:
        assert raw_text == "Teksti"
        calls["provision_overrides"] += 1
        return ()

    def fake_section_overrides(
        _tree: etree._Element,
        _amendment_id: str,
        *,
        raw_text: str | None = None,
    ) -> tuple:
        assert raw_text == "Teksti"
        calls["section_overrides"] += 1
        return ()

    monkeypatch.setattr(frontend_compile, "_tree_title", fake_title)
    monkeypatch.setattr(metadata, "_statute_issue_date", fake_issue)
    monkeypatch.setattr(metadata, "_amendment_effective_date_with_step", fake_effective)
    monkeypatch.setattr(metadata, "_amendment_expiry_date", fake_expiry)
    monkeypatch.setattr(metadata, "_temporary_provision_expiry_overrides", fake_provision_overrides)
    monkeypatch.setattr(metadata, "_temporary_section_expiry_overrides", fake_section_overrides)

    assert model.title() == "Cached title"
    assert model.issue_date() == dt.date(2020, 1, 2)
    assert model.effective_date() == dt.date(2020, 3, 4)
    assert model.effective_date_with_step() == (dt.date(2020, 3, 4), "test-step")
    assert model.expiry_date() == dt.date(2020, 12, 31)
    assert model.metadata_surface() is model.metadata_surface()

    metadata_first = model.amendment_tree_metadata("2020/2")
    metadata_second = model.amendment_tree_metadata("2020/2")

    assert metadata_first is metadata_second
    assert metadata_first.source_title == "Cached title"
    assert calls == {
        "title": 1,
        "issue": 1,
        "effective": 1,
        "expiry": 1,
        "provision_overrides": 1,
        "section_overrides": 1,
    }


def test_source_model_metadata_seed_is_reverified_against_xml_adapter_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_bytes = (
        b"<akomaNtoso><act><meta><identification><FRBRWork>"
        b'<FRBRdate name="dateIssued" date="2020-01-02"/>'
        b"</FRBRWork></identification><proprietary>"
        b'<dateEntryIntoForce date="2020-03-04"/>'
        b"</proprietary></meta><preface><docTitle>Seeded title</docTitle></preface>"
        b"<body>Teksti</body></act></akomaNtoso>"
    )
    tree = etree.fromstring(source_bytes)
    qualification = qualify_fixed_entry_into_force_authority(
        tree,
        source_ref="2020/3",
        source_bytes=source_bytes,
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2020/3",
        source_bytes=source_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=dt.date(2020, 1, 2),
            source_title="Seeded title",
            effective_date=dt.date(2020, 3, 4),
            effective_date_step="metadata",
            effective_date_qualification=qualification,
        ),
    )
    calls = {"title": 0, "issue": 0, "effective": 0, "expiry": 0}

    import lawvm.finland.frontend_compile as frontend_compile
    import lawvm.finland.metadata as metadata

    original_title = frontend_compile._tree_title
    original_issue = metadata._statute_issue_date
    original_effective = metadata._amendment_effective_date_with_step

    def fake_title(adapter_tree: etree._Element) -> str:
        calls["title"] += 1
        return original_title(adapter_tree)

    def fake_issue(adapter_tree: etree._Element) -> dt.date | None:
        calls["issue"] += 1
        return original_issue(adapter_tree)

    def fake_effective(
        adapter_tree: etree._Element,
        *,
        precomputed_issue_date: dt.date | None = None,
    ) -> tuple[dt.date | None, str]:
        calls["effective"] += 1
        return original_effective(
            adapter_tree,
            precomputed_issue_date=precomputed_issue_date,
        )

    def fake_expiry(_tree: etree._Element, *, raw_text: str | None = None) -> None:
        assert raw_text == "Seeded titleTeksti"
        calls["expiry"] += 1
        return None

    monkeypatch.setattr(frontend_compile, "_tree_title", fake_title)
    monkeypatch.setattr(metadata, "_statute_issue_date", fake_issue)
    monkeypatch.setattr(metadata, "_amendment_effective_date_with_step", fake_effective)
    monkeypatch.setattr(metadata, "_amendment_expiry_date", fake_expiry)

    assert model.title() == "Seeded title"
    assert model.issue_date() == dt.date(2020, 1, 2)
    assert model.effective_date() == dt.date(2020, 3, 4)
    assert model.effective_date_with_step() == (
        dt.date(2020, 3, 4),
        "metadata",
    )
    assert model.expiry_date() is None
    assert calls == {"title": 1, "issue": 1, "effective": 1, "expiry": 1}


def test_source_model_exposes_commencement_expiry_override() -> None:
    tree = etree.fromstring(
        """
        <akomaNtoso>
          <act>
            <body>
              <hcontainer name="entryIntoForce">
                <content>
                  <p>muutetaan sosiaalihuoltolain väliaikaisesta muuttamisesta annetun lain
                  (1428/2004) voimaantulosäännös, sellaisena kuin se on laissa 1105/2008,
                  seuraavasti: Tämä laki tulee voimaan 1 päivänä tammikuuta 2005 ja on
                  voimassa 31 päivään joulukuuta 2014.</p>
                </content>
              </hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """.encode()
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2010/1314")

    override = model.commencement_expiry_override("2010/1314")

    assert override is not None
    assert override.target_mid == "2004/1428"
    assert override.labels is None
    assert override.fallback_effective == dt.date(2005, 1, 1)
    assert override.expiry == dt.date(2014, 12, 31)


def test_source_model_exposes_section_commencement_overrides() -> None:
    tree = etree.fromstring(
        (
            '<act name="main"><body><hcontainer name="entryIntoForce"><content><p>'
            "Tämä laki tulee voimaan 1 päivänä syyskuuta 2023. "
            "Lain 51 a ja 51 b § tulevat kuitenkin voimaan 1 päivänä marraskuuta 2024."
            "</p></content></hcontainer></body></act>"
        ).encode()
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2023/116")

    reading = model.scoped_commencement_effective_overrides("2023/116")

    assert not reading.refusals
    [override] = reading.sections
    assert override.target_statute == "2023/116"
    assert override.chapter_section_map() == {None: {"51a", "51b"}}
    assert override.effective_date == dt.date(2024, 11, 1)


def test_source_model_exposes_subsection_commencement_overrides() -> None:
    tree = etree.fromstring(
        (
            '<act name="main"><body><hcontainer name="entryIntoForce"><content><p>'
            "Tämä laki tulee voimaan 1 päivänä tammikuuta 2023. "
            "Lain 3 a §:n 1 momentti, 14 §:n 1 momentti sekä 14 a ja 15 b § "
            "tulevat kuitenkin voimaan vasta 1 päivänä tammikuuta 2028."
            "</p></content></hcontainer></body></act>"
        ).encode()
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2022/876")

    reading = model.scoped_commencement_effective_overrides("2022/876")

    assert not reading.refusals
    [override] = reading.exact_addresses
    assert override.target_statute == "2022/876"
    assert {str(address) for address in override.addresses} == {
        "section:3a/subsection:1",
        "section:14/subsection:1",
    }
    assert override.effective_date == dt.date(2028, 1, 1)


def test_source_model_exposes_operative_body_repeal_candidate() -> None:
    source_bytes = b"""
        <akomaNtoso>
          <act>
            <preamble><formula name="enactingClause"><p>saadetaar:</p></formula></preamble>
            <body>
              <hcontainer name="statuteTextWrapper">
                <content><p>Taten kumotaan asetuksen 9 \xc2\xa7.</p></content>
              </hcontainer>
              <hcontainer name="conclusions"><content><p>allekirjoitukset</p></content></hcontainer>
            </body>
          </act>
        </akomaNtoso>
        """
    tree = etree.fromstring(
        source_bytes
    )
    model = AmendmentSourceModel.from_tree(
        tree,
        source_ref="2000/1",
        source_bytes=source_bytes,
    )

    assert model.source_xml_bytes() is source_bytes
    assert model.operative_body_repeal_candidate() == "Taten kumotaan asetuksen 9 §."


def test_source_model_owns_frontend_normalization_xml_adapter() -> None:
    tree = _tree()
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/8")
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    calls: list[dict[str, object]] = []

    def fake_compile_ops(**kwargs: object) -> PhaseResult[list[AmendmentOp]]:
        calls.append(kwargs)
        return PhaseResult(output=[])

    result = model.normalize_and_compile_ops(
        compile_ops=fake_compile_ops,
        johto="muutetaan 5 §",
        master=state,
        base_ir=state.ir,
        amendment_id="2000/8",
        source_title="Testilaki",
        used_preamble_body_fallback=False,
        parent_id="1999/1",
        strict_profile=None,
        parse_result=None,
        regex_recognition_coverage_out=None,
        amendment_metadata=None,
    )

    assert result.output == []
    assert len(calls) == 1
    assert calls[0]["muutos_tree"] is tree
    assert calls[0]["amendment_id"] == "2000/8"
    assert calls[0]["parent_id"] == "1999/1"


def test_source_model_owns_op_enrichment_xml_adapter() -> None:
    tree = _tree()
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/9")
    op = AmendmentOp(
        op_id="replace_5",
        op_type=OpType.REPLACE,
        **fi_section_target("5"),
    )
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def fake_enrich_ops(
        *args: object,
        **kwargs: object,
    ) -> list[AmendmentOp]:
        calls.append((args, kwargs))
        return [op]

    result = model.enrich_ops_from_amendment_tree(
        enrich_ops=fake_enrich_ops,
        ops=[op],
        amendment_id="2000/9",
        johto="muutetaan 5 §",
        parent_id="1999/1",
    )

    assert result == [op]
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[:5] == ([op], "2000/9", tree, None, "muutetaan 5 §")
    assert kwargs["parent_id"] == "1999/1"
    assert kwargs["metadata"] is model.amendment_tree_metadata("2000/9")


def test_source_model_payload_lookup_matches_direct_xml_lookup() -> None:
    tree = _tree()
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/3")

    direct_ir, direct_cross_ir = _find_muutos_ir(
        tree,
        "section",
        "5",
        "2",
        "5",
    )
    payload_lookup = model.lookup_payload_ir("section", "5", "2", "5")
    inventory_payload_lookup = model.lookup_payload_ir("section", "5", target_part="5")

    assert model.lookup_payload_ir("section", "5", "2", "5") is model.lookup_payload_ir(
        "section",
        "5",
        "2",
        "5",
    )
    assert payload_lookup.lookup_status == "missing"
    assert payload_lookup.body_lookup_status == "missing"
    assert payload_lookup.payload_basis == "none"
    assert payload_lookup.payload_ir is None
    assert payload_lookup.cross_heading_ir is None
    assert model.find_payload_ir("section", "5", "2", "5") == (None, None)
    assert inventory_payload_lookup.lookup_status == "unique"
    assert inventory_payload_lookup.body_lookup_status == "unique"
    assert inventory_payload_lookup.payload_basis == "body_inventory"
    assert inventory_payload_lookup.payload_ir == direct_ir
    assert inventory_payload_lookup.cross_heading_ir == direct_cross_ir


def test_source_model_payload_lookup_canonicalizes_swedish_chapter_marker() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>7 kap.</num>
                <section>
                  <num>4 \xc2\xa7</num>
                  <content><p>Svensk text.</p></content>
                </section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/7")
    lookup = model.lookup_payload_ir("section", "4", target_chapter="7kap")

    assert lookup.lookup_status == "unique"
    assert lookup.query.chapter == "7"
    assert lookup.body_candidates[0].chapter_label == "7"


def test_source_model_chapter_effect_target_has_one_canonical_segment() -> None:
    target = AmendmentSourceModel._lookup_effect_target(
        "chapter",
        "2a",
        "2a",
        "5",
    )

    assert type(target) is LegalAddress
    assert target.path == (("part", "5"), ("chapter", "2a"))


def test_source_model_chapter_effect_target_rejects_conflicting_enclosing_chapter() -> None:
    with pytest.raises(ValueError, match="conflicting enclosing chapter"):
        AmendmentSourceModel._lookup_effect_target("chapter", "2a", "3", None)


def test_source_model_effect_target_rejects_unknown_unit_kind() -> None:
    with pytest.raises(ValueError, match="supported target unit kind"):
        AmendmentSourceModel._lookup_effect_target("node", "8", None, None)


def test_source_model_payload_lookup_keeps_chapter_scope_after_plain_cross_heading() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>4 luku</num>
                <heading>Sulautuminen</heading>
                <crossHeading>Sulautumisen m\xc3\xa4\xc3\xa4ritelm\xc3\xa4 ja toteuttamistavat</crossHeading>
                <section>
                  <num>60 \xc2\xa7</num>
                  <subsection><content><p>S\xc3\xa4\xc3\xa4st\xc3\xb6pankki voi sulautua.</p></content></subsection>
                </section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2007/1423")

    lookup = model.lookup_payload_ir("section", "60", target_chapter="4")

    assert [unit.unit_id for unit in lookup.body_candidates] == ["section:4/60"]
    assert lookup.lookup_status == "unique"
    assert lookup.payload_basis == "body_inventory"
    assert lookup.payload_ir is not None


def test_source_model_real_chapter_payload_lookup_uses_current_source_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>2 luku</num>
                <heading>Otsikko</heading>
                <section>
                  <num>5 \xc2\xa7</num>
                  <subsection><content><p>Chapter-owned payload.</p></content></subsection>
                </section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/12")

    import lawvm.finland.amendment_payload_lookup as payload_lookup

    def fail_full_xml_lookup(*_args: object, **_kwargs: object) -> None:
        pytest.fail("real chapter source-model payload lookup must not rescan the XML root")

    monkeypatch.setattr(payload_lookup, "_find_muutos_ir", fail_full_xml_lookup)

    lookup = model.lookup_payload_ir("chapter", "2")

    assert lookup.lookup_status == "unique"
    assert lookup.payload_basis == "body_inventory"
    assert lookup.payload_ir is not None
    assert lookup.payload_ir.kind is IRNodeKind.CHAPTER
    assert lookup.payload_ir.label == "2"
    assert "Chapter-owned payload" in irnode_to_text(lookup.payload_ir)


def test_source_model_paired_chapter_payload_lookup_does_not_duplicate_subject_scope() -> None:
    operation_tree = etree.fromstring(
        """
        <akomaNtoso>
          <act><body>
            <chapter><num>7 luku</num><heading>FI otsikko</heading>
              <section><num>129 a \xc2\xa7</num>
                <subsection><content>FI operation text.</content></subsection>
              </section>
            </chapter>
          </body></act>
        </akomaNtoso>
        """
    )
    payload_tree = etree.fromstring(
        """
        <akomaNtoso>
          <act><body>
            <chapter><num>7 kap.</num><heading>SV rubrik</heading>
              <section><num>129 a \xc2\xa7</num>
                <subsection><content>SV body text.</content></subsection>
              </section>
            </chapter>
          </body></act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2015/193",
        payload_tree=payload_tree,
        payload_language=LanguageTag(value="sv"),
    )

    lookup = model.lookup_payload_ir("chapter", "7")

    assert lookup.lookup_status == "unique"
    assert lookup.query.chapter is None
    assert lookup.query.part is None
    assert lookup.payload_ir is not None
    assert lookup.payload_ir.kind is IRNodeKind.CHAPTER
    assert lookup.payload_ir.label == "7"
    assert "SV rubrik" in irnode_to_text(lookup.payload_ir)
    assert "SV body text" in irnode_to_text(lookup.payload_ir)


def test_source_model_proves_paired_preceding_cross_heading_payload() -> None:
    operation_tree = etree.fromstring(
        """
        <akomaNtoso><act><body>
          <chapter><num>5 luku</num>
            <crossHeading>FI työntekijän ja yrittäjän asema</crossHeading>
            <section><num>72 §</num><subsection><content>FI body.</content></subsection></section>
            <crossHeading>FI later context</crossHeading>
            <section><num>76 §</num><subsection><content>FI later body.</content></subsection></section>
          </chapter>
        </body></act></akomaNtoso>
        """
    )
    payload_tree = etree.fromstring(
        """
        <akomaNtoso><act><body>
          <chapter><num>5 kap.</num>
            <crossHeading>SV arbetstagarens och företagarens ställning</crossHeading>
            <section><num>72 §</num><subsection><content>SV body.</content></subsection></section>
            <crossHeading>SV senare kontext</crossHeading>
            <section><num>76 §</num><subsection><content>SV senare text.</content></subsection></section>
          </chapter>
        </body></act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2013/1218",
        payload_tree=payload_tree,
        payload_language=LanguageTag(value="sv"),
    )

    lookup = model.lookup_preceding_cross_heading_payload("70")

    assert lookup.lookup_status == "unique"
    assert lookup.payload_basis == "preceding_cross_heading"
    assert lookup.payload_ir is not None
    assert lookup.payload_ir.kind is IRNodeKind.SECTION
    assert lookup.payload_ir.label == "70"
    assert any(
        child.kind is IRNodeKind.HEADING
        and irnode_to_text(child) == "SV arbetstagarens och företagarens ställning"
        for child in lookup.payload_ir.children
    )
    assert lookup.cross_heading_ir is not None
    assert irnode_to_text(lookup.cross_heading_ir) == (
        "SV arbetstagarens och företagarens ställning"
    )
    assert lookup.payload_binding is not None
    assert lookup.payload_binding.binding_status.value == "PROVED"
    assert lookup.payload_binding.payload_source_address.path == (("chapter", "5"), ("section", "72"))
    assert (
        "fi.payload.preceding_cross_heading.section_heading_carrier.v1"
        in lookup.payload_binding.proof_refs
    )


def test_native_cross_heading_binding_uses_explicit_fi_expression_witness() -> None:
    """Native FI source bindings do not require a synthetic payload language."""

    operation_tree = etree.fromstring(
        """
        <akomaNtoso><act>
          <meta><identification><FRBRExpression>
            <FRBRlanguage language="fin"/>
          </FRBRExpression></identification></meta>
          <body>
            <chapter><num>5 luku</num>
              <crossHeading>FI työntekijän asema</crossHeading>
              <section><num>72 §</num>
                <subsection><content>FI body.</content></subsection>
              </section>
            </chapter>
          </body>
        </act></akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(
        operation_tree,
        source_ref="2013/1218",
        source_bytes=etree.tostring(operation_tree, encoding="utf-8"),
    )

    lookup = model.lookup_preceding_cross_heading_payload("70")

    assert lookup.lookup_status == "unique"
    assert lookup.payload_binding is not None
    assert lookup.payload_binding.payload_expression_ref.expression.language.value == "fi"
    assert "source_preceding_cross_heading_unique" in lookup.payload_binding.proof_refs


def test_source_model_payload_lookup_converts_only_selected_source_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section>
                <num>1 \xc2\xa7</num>
                <subsection><content><p>first payload</p></content></subsection>
              </section>
              <section>
                <num>2 \xc2\xa7</num>
                <subsection><content><p>second payload</p></content></subsection>
              </section>
            </body>
          </act>
        </akomaNtoso>
        """
    )

    import lawvm.finland.amendment_payload_lookup as payload_lookup

    calls = 0
    real_payload_from_node = payload_lookup._payload_ir_from_muutos_node

    def counted_payload_from_node(
        muutos_sec: etree._Element,
        *,
        target_unit_kind: str,
        target_norm: str,
    ):
        nonlocal calls
        calls += 1
        return real_payload_from_node(
            muutos_sec,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
        )

    monkeypatch.setattr(
        payload_lookup,
        "_payload_ir_from_muutos_node",
        counted_payload_from_node,
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/10")

    first = model.lookup_payload_ir("section", "1")
    again = model.lookup_payload_ir("section", "1")

    assert first is again
    assert first.payload_ir is not None
    assert "first payload" in irnode_to_text(first.payload_ir)
    assert calls == 1


def test_source_model_chapter_payload_lookup_uses_logical_pseudo_chapter_segments() -> None:
    xml = get_corpus_store().read_source("1997/611")
    assert xml is not None
    model = AmendmentSourceModel.from_tree(etree.fromstring(xml), source_ref="1997/611")

    chapter_16a = model.lookup_payload_ir("chapter", "16a")
    chapter_16b = model.lookup_payload_ir("chapter", "16b")

    assert chapter_16a.lookup_status == "unique"
    assert chapter_16a.payload_ir is not None
    assert chapter_16a.payload_ir.kind is IRNodeKind.CHAPTER
    assert chapter_16a.payload_ir.label == "16a"
    chapter_16a_text = irnode_to_text(chapter_16a.payload_ir)
    assert "Vakuutuskannan luovuttaminen" in chapter_16a_text
    assert "Jakautuminen" not in chapter_16a_text
    assert all(
        child.label != "16bluku"
        for child in chapter_16a.payload_ir.children
        if child.kind is IRNodeKind.SECTION
    )

    assert chapter_16b.lookup_status == "unique"
    assert chapter_16b.payload_ir is not None
    assert chapter_16b.payload_ir.kind is IRNodeKind.CHAPTER
    assert chapter_16b.payload_ir.label == "16b"
    assert "Jakautuminen" in irnode_to_text(chapter_16b.payload_ir)
    assert [
        child.label
        for child in chapter_16b.payload_ir.children
        if child.kind is IRNodeKind.SECTION
    ] == ["1", "2", "3", "4", "5", "6", "7", "8"]


def test_source_model_chapter_payload_lookup_salvages_marker_only_pseudo_chapter() -> None:
    xml = get_corpus_store().read_source("1995/1396")
    assert xml is not None
    model = AmendmentSourceModel.from_tree(etree.fromstring(xml), source_ref="1995/1396")

    lookup = model.lookup_payload_ir("chapter", "8a")

    assert lookup.lookup_status == "unique"
    assert lookup.payload_basis == "body_inventory"
    assert lookup.payload_ir is not None
    assert lookup.payload_ir.kind is IRNodeKind.CHAPTER
    assert lookup.payload_ir.label == "8a"
    assert "Kansainvälinen hakemus" in irnode_to_text(lookup.payload_ir)
    assert all(child.kind is not IRNodeKind.SECTION for child in lookup.payload_ir.children)


def test_source_model_section_payload_text_uses_typed_payload_ir() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section>
                <num>5 \xc2\xa7</num>
                <content><p>Vuodelta 1984 toimitettavassa verotuksessa teksti.</p></content>
              </section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="1982/1035")

    result = model.lookup_section_payload_text("5")
    repeated = model.lookup_section_payload_text(" 5 ")

    assert result.lookup_status == "unique"
    assert result.payload_lookup_status == "unique"
    assert result.payload_basis == "body_inventory"
    assert "Vuodelta 1984 toimitettavassa verotuksessa" in result.text
    assert repeated is result


def test_source_model_unique_section_source_text_contains_uses_observed_text() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section>
                <num>5 \xc2\xa7</num>
                <content><p>T\xc3\xa4m\xc3\xa4 laki on voimassa 31.12.2025 asti.</p></content>
              </section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2025/1")

    assert model.unique_section_source_text_contains("5", "VOIMASSA") is True
    assert model.unique_section_source_text_contains("5", "puuttuu") is False
    assert model.unique_section_source_text_contains("6", "voimassa") is None


def test_source_model_payload_lookup_does_not_xml_fallback_for_non_unique_body_verdicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter><num>1 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
              <chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/10")

    def fail_xml_lookup(*_args: object, **_kwargs: object) -> None:
        pytest.fail("typed non-unique payload lookup must not fall back to XML")

    monkeypatch.setattr(AmendmentSourceModel, "find_xml_node", fail_xml_lookup, raising=False)

    ambiguous = model.lookup_payload_ir("section", "5")
    assert ambiguous.lookup_status == "ambiguous"
    assert ambiguous.body_lookup_status == "ambiguous"
    assert ambiguous.payload_basis == "none"
    assert ambiguous.payload_ir is None

    missing = model.lookup_payload_ir("section", "6")
    assert missing.lookup_status == "missing"
    assert missing.body_lookup_status == "missing"
    assert missing.payload_basis == "none"
    assert missing.payload_ir is None

    scoped_mismatch = model.lookup_payload_ir("section", "5", target_chapter="3")
    assert scoped_mismatch.lookup_status == "missing"
    assert scoped_mismatch.body_lookup_status == "missing"
    assert scoped_mismatch.payload_basis == "none"
    assert scoped_mismatch.payload_ir is None


def test_source_model_payload_lookup_resolves_duplicate_coverage_refs_by_unit_id() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <section>
                <num>4 a \xc2\xa7</num>
                <subsection><content><p>foo</p></content></subsection>
              </section>
              <section>
                <num>4 a \xc2\xa7</num>
                <subsection><content><p>bar</p></content></subsection>
              </section>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/11")
    coverage_units = model.body_coverage_units()
    source_refs = [unit.payload_ref for unit in coverage_units]
    assert isinstance(source_refs[0], BodyCoveragePayloadRef)
    assert isinstance(source_refs[1], BodyCoveragePayloadRef)

    first = model.lookup_payload_ir_for_coverage_ref(source_refs[0])
    second = model.lookup_payload_ir_for_coverage_ref(source_refs[1])

    assert first.lookup_status == "unique"
    assert first.body_lookup_status == "ambiguous"
    assert first.payload_basis == "coverage_payload_ref"
    assert first.payload_ir is not None
    assert "foo" in irnode_to_text(first.payload_ir)
    assert second.lookup_status == "unique"
    assert second.body_lookup_status == "ambiguous"
    assert second.payload_basis == "coverage_payload_ref"
    assert second.payload_ir is not None
    assert "bar" in irnode_to_text(second.payload_ir)


def test_source_model_payload_lookup_exposes_missing_and_ambiguous_verdicts() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter><num>1 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
              <chapter><num>2 luku</num><section><num>5 \xc2\xa7</num></section></chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/10")

    ambiguous = model.lookup_payload_ir("section", "5")
    assert ambiguous.lookup_status == "ambiguous"
    assert ambiguous.body_lookup_status == "ambiguous"
    assert ambiguous.payload_basis == "none"
    assert tuple(unit.chapter_label for unit in ambiguous.body_candidates) == ("1", "2")
    assert ambiguous.payload_ir is None
    assert ambiguous.cross_heading_ir is None

    missing = model.lookup_payload_ir("section", "6")
    assert missing.lookup_status == "missing"
    assert missing.body_lookup_status == "missing"
    assert missing.payload_basis == "none"
    assert missing.payload_ir is None
    assert missing.cross_heading_ir is None


def test_source_model_precreates_source_body_chapters() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>7 luku</num>
                <section><num>45 \xc2\xa7</num><content><p>Text.</p></content></section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/4")

    result = model.pre_create_amendment_chapters(state, "2000/4")

    assert result is not None
    assert result.created_refs[0].chapter_label == "7"
    assert result.state.find("chapter", "7") is not None


def test_source_model_exposes_cached_source_chapter_declarations() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <part>
                <num>V osa</num>
                <chapter>
                  <num>7 luku</num>
                  <section><num>45 \xc2\xa7</num></section>
                  <section><num>46 \xc2\xa7</num></section>
                </chapter>
              </part>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/4")

    chapters = model.source_chapters()

    assert chapters is model.source_chapters()
    assert len(chapters) == 1
    assert chapters[0].part_label == "5"
    assert chapters[0].chapter_label == "7"
    assert chapters[0].section_labels == ("45", "46")


def test_source_model_exposes_cached_source_pseudo_chapter_declarations() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <body>
              <chapter>
                <num>7 luku</num>
                <section>
                  <num>7 a luku</num>
                  <section><num>55 \xc2\xa7</num></section>
                </section>
              </chapter>
            </body>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/6")

    pseudo_chapters = model.source_pseudo_chapters()

    assert pseudo_chapters is model.source_pseudo_chapters()
    assert len(pseudo_chapters) == 1
    assert pseudo_chapters[0].part_label == ""
    assert pseudo_chapters[0].chapter_label == "7a"
    assert pseudo_chapters[0].num_text == "7 a luku"


def test_source_model_precreate_chapters_returns_none_without_body() -> None:
    tree = etree.fromstring(b"<akomaNtoso><act/></akomaNtoso>")
    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/5")

    assert model.pre_create_amendment_chapters(state, "2000/5") is None


def test_source_model_preamble_text_and_content_authorization() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <preamble><p>lis\xc3\xa4t\xc3\xa4\xc3\xa4n lakiin uusi 4 \xc2\xa7</p></preamble>
            <body/>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/6")

    assert "lisätään" in model.preamble_text()
    assert model.source_text() is model.source_text()
    assert model.source_text_contains("LISÄTÄÄN")
    assert not model.source_text_contains("")
    assert model.has_uncovered_recovery_content_ops([])


def test_source_model_content_authorization_uses_typed_selector(monkeypatch) -> None:
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(b"<akomaNtoso><act><body/></act></akomaNtoso>"),
        source_ref="2000/6",
    )
    section_op = AmendmentOp(
        op_id="section_content",
        op_type=OpType.REPLACE,
        **fi_section_target("4"),
    )
    chapter_op = AmendmentOp(
        op_id="chapter_content",
        op_type=OpType.INSERT,
        **fi_chapter_target("2"),
    )
    heading_op = AmendmentOp(
        op_id="heading_content",
        op_type=OpType.REPLACE,
        **fi_section_target("4", special_raw="otsikko"),
    )
    unknown_facet_op = AmendmentOp(
        op_id="unknown_facet_content",
        op_type=OpType.REPLACE,
        target_unit_kind="section",
        target_section="4",
        target_special="unknown_special",
    )

    def _forbidden_legacy_projection(_selector):
        raise AssertionError("content authorization must not read target_cols")

    monkeypatch.setattr(TargetSelectorCodecV1, "to_legacy", _forbidden_legacy_projection)

    assert model.has_uncovered_recovery_content_ops([section_op])
    assert model.has_uncovered_recovery_content_ops([chapter_op])
    assert not model.has_uncovered_recovery_content_ops([heading_op])
    assert not model.has_uncovered_recovery_content_ops([unknown_facet_op])


def test_source_model_builds_uncovered_recovery_context() -> None:
    tree = etree.fromstring(
        b"""
        <akomaNtoso>
          <act>
            <preamble><p>muutetaan 4 \xc2\xa7 ja lis\xc3\xa4t\xc3\xa4\xc3\xa4n uusi 9 luku</p></preamble>
            <body/>
          </act>
        </akomaNtoso>
        """
    )
    model = AmendmentSourceModel.from_tree(tree, source_ref="2000/7")
    op = AmendmentOp(
        op_id="insert_4",
        op_type=OpType.INSERT,
        **fi_section_target("4"),
    )

    context = model.build_uncovered_recovery_context(
        ops=[op],
        new_chapter_labels={"2"},
    )

    assert "2" in context.owned_chapter_labels
    assert "4" in context.johto_mentioned_labels
    assert "9" in context.source_owned_insert_chapter_labels


# ---------------------------------------------------------------------------
# Intrinsic content-digest binding (source identity plane)
# ---------------------------------------------------------------------------


def _digest_source_bytes(suffix: bytes = b"") -> bytes:
    return (
        b"<akomaNtoso><act><body><section><num>1 \xc2\xa7</num>"
        b"<content>teksti.</content></section></body></act></akomaNtoso>" + suffix
    )


def test_source_model_binds_content_digest_when_bytes_present():
    import hashlib

    raw = _digest_source_bytes()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(raw),
        source_ref="2020/100",
        source_bytes=raw,
    )

    assert model.source_digest is not None
    assert model.source_digest.digest_algorithm == "sha256"
    # Content-addressed: digest is sha256 of the actual bytes, not the source_ref.
    assert model.source_digest.digest == hashlib.sha256(raw).hexdigest()
    assert model.source_digest.digest != hashlib.sha256(b"2020/100").hexdigest()
    assert model.pre_correction_digest is None


def test_source_model_digest_is_content_addressed_not_name_addressed():
    a = _digest_source_bytes(b"<!--a-->")
    b = _digest_source_bytes(b"<!--b-->")

    # Same source_ref, different bytes -> different digest.
    model_a = AmendmentSourceModel.from_tree(
        etree.fromstring(a), source_ref="2020/100", source_bytes=a
    )
    model_b = AmendmentSourceModel.from_tree(
        etree.fromstring(b), source_ref="2020/100", source_bytes=b
    )
    assert model_a.source_digest is not None
    assert model_b.source_digest is not None
    assert model_a.source_digest.digest != model_b.source_digest.digest


def test_source_model_no_digest_when_no_bytes():
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(_digest_source_bytes()),
        source_ref="2020/100",
    )
    assert model.source_digest is None
    assert model.pre_correction_digest is None


def test_source_model_pre_post_correction_digest_pair():
    import hashlib

    pre = _digest_source_bytes(b"<!--uncorrected-->")
    post = _digest_source_bytes(b"<!--corrected-->")

    model = AmendmentSourceModel.from_tree(
        etree.fromstring(post),
        source_ref="2020/100",
        source_bytes=post,
        pre_correction_bytes=pre,
    )

    assert model.source_digest is not None
    assert model.pre_correction_digest is not None
    # The pair witnesses the correction as a content change.
    assert model.pre_correction_digest.digest == hashlib.sha256(pre).hexdigest()
    assert model.source_digest.digest == hashlib.sha256(post).hexdigest()
    assert model.source_digest.digest != model.pre_correction_digest.digest


def test_source_model_no_pre_correction_digest_when_bytes_unchanged():
    same = _digest_source_bytes()
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(same),
        source_ref="2020/100",
        source_bytes=same,
        pre_correction_bytes=same,
    )
    # No correction happened -> no separate pre-correction witness.
    assert model.pre_correction_digest is None
    assert model.source_digest is not None
