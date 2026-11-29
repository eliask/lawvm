"""A retained Article paragraph quote requires source and application ownership."""

from collections.abc import Iterator
from copy import deepcopy
from typing import Any

import pytest
from farchive import Farchive
from lxml import etree as ET

from lawvm.core.ir import IRStatute
from lawvm.corpus_store import resolve_farchive_path
from lawvm.uk_legislation.effect_compiler import compile_effect_to_ir_ops
from lawvm.uk_legislation.effect_source_selection import EffectSourceSelection, select_source_for_effect
from lawvm.uk_legislation.effects import UKEffectRecord, load_effects_for_statute_from_archive
from lawvm.uk_legislation.replay_conserved import replay_uk_ops_conserved
from lawvm.uk_legislation.retained_article_substitution import (
    RETAINED_ARTICLE_APPLICATION_UNAVAILABLE_RULE,
    RETAINED_ARTICLE_SCOPE_UNREAD_RULE,
)
from lawvm.uk_legislation.source_context import evict_source_root_caches
from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB"
)[0]
_OFFICIAL_CONTROLS = ("eur/2019/2074", "key-f8f9eb94926a67bdbdb0f4037dd6cc5b")
_TAXONOMY = ("eur/2020/852", "key-d106a250c95fadfc9b96be17f617b849")


@pytest.fixture(params=[_OFFICIAL_CONTROLS, _TAXONOMY])
def source(request: pytest.FixtureRequest) -> Iterator[tuple[UKEffectRecord, EffectSourceSelection, IRStatute]]:
    if not _ARCHIVE.exists():
        pytest.skip("UK farchive is not available")
    work, effect_id = request.param
    with Farchive(str(_ARCHIVE), readonly=True) as archive:
        effect = next(row for row in load_effects_for_statute_from_archive(work, archive) if row.effect_id == effect_id)
        selection = select_source_for_effect(
            effect=effect,
            archive=archive,
            applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={},
            enacted_extraction_cache={},
            effect_diagnostics_out=[],
        )
        data = archive.get(f"https://www.legislation.gov.uk/{work}/enacted/data.xml")
        assert data is not None
        base = parse_uk_statute_ir_bytes(data, statute_id=work)
        try:
            yield effect, selection, base
        finally:
            evict_source_root_caches(selection.source_context.root)


def _blocked_replay(
    effect: UKEffectRecord,
    source: ET._Element,
    root: ET._Element,
    authority_layer: str,
    base: IRStatute,
) -> dict[str, Any]:
    rejections: list[dict[str, Any]] = []
    operations = compile_effect_to_ir_ops(
        effect, source, source_root=root, source_authority_layer=authority_layer,
        lowering_rejections_out=rejections,
    )
    replay = replay_uk_ops_conserved(base, operations, allow_oracle_alignment=False)
    assert replay.statute == base
    assert operations == []
    assert len(rejections) == 1
    assert rejections[0]["blocking"] is True
    assert rejections[0]["strict_disposition"] == "block"
    return rejections[0]


@pytest.mark.parametrize("strict_profile", [None, "uk_ingestion_v1"])
def test_archived_paragraph_and_geography_are_conserved(source, strict_profile, monkeypatch):
    if strict_profile is None:
        monkeypatch.delenv("LAWVM_UK_STRICT_PROFILE", raising=False)
    else:
        monkeypatch.setenv("LAWVM_UK_STRICT_PROFILE", strict_profile)
    effect, selection, base = source
    original = selection.source_context.root
    assert original is not None and selection.extracted_el is not None
    before = ET.tostring(original)
    result = _blocked_replay(effect, selection.extracted_el, original, selection.source_context.authority_layer, base)
    assert ET.tostring(original) == before
    assert result["rule_id"] == RETAINED_ARTICLE_APPLICATION_UNAVAILABLE_RULE
    assert selection.source_context.authority_layer == "AFFECTING_ACT_ENACTED_TEXT"
    assert result["source_document_uri"] == selection.extracted_el.get("DocumentURI")
    assert result["source_document_uri"].endswith("/enacted")
    assert result["effects_extent"] == "E+W+S+N.I."
    paragraph = result["payload"]
    assert paragraph["kind"] == "subsection"
    assert paragraph["label"] == "5"
    if effect.effect_id == _OFFICIAL_CONTROLS[1]:
        assert result["target"] == "section:3/subsection:5"
        assert result["article_chapeau"] == "In Article 3—"
        assert result["territorial_application"] == "E+W+S"
        assert paragraph["text"].endswith("at the place of destination of the consignment—")
        first, second = paragraph["children"]
        assert first["label"] == "a"
        assert first["text"] == "in accordance with Delegated Regulation (EU) 2019/1666, or"
        assert second["label"] == "b"
        assert "returning to the Crown Dependencies via a point of entry in Great Britain" in second["text"]
    else:
        assert result["target"] == "section:12/subsection:5"
        assert result["article_chapeau"] == "In Article 12—"
        assert not result["territorial_application"]
        assert paragraph["text"] == (
            "The Treasury must make the regulations in paragraph 2 above no later than 1 January 2024."
        )
        assert paragraph["children"] == []


@pytest.mark.parametrize("defect", ["work", "article", "quote_number", "quote_sibling", "governing_tail", "detached"])
def test_unowned_retained_article_source_remains_blocked(source, defect):
    effect, selection, base = source
    assert selection.extracted_el is not None and selection.source_context.root is not None
    root = ET.fromstring(ET.tostring(selection.source_context.root))
    (extracted,) = (node for node in root.iter() if node.get("id") == selection.extracted_el.get("id"))
    namespace = "{" + (ET.QName(extracted).namespace or "") + "}"
    quote = extracted.find(f"./{namespace}P3para/{namespace}BlockAmendment/{namespace}P1")
    assert quote is not None
    parents = tuple(extracted.iterancestors())
    match defect:
        case "work":
            parents[4][0].text = "Regulation (EU) 2020/999"
        case "article":
            parents[0][0].text = "In Article 99—"
        case "quote_number":
            quote[0].text = "55"
        case "quote_sibling":
            quote.tail = "This substitution applies only if the Commission approves."
        case "governing_tail":
            parents[7].tail = "This Part applies only if the Commission approves."
        case "detached":
            extracted = ET.fromstring(ET.tostring(extracted))
    result = _blocked_replay(effect, extracted, root, selection.source_context.authority_layer, base)
    assert result["rule_id"] == RETAINED_ARTICLE_SCOPE_UNREAD_RULE
    assert "payload" not in result


@pytest.mark.parametrize("defect", [
    "duplicate_before", "duplicate_after", "later_start", "narrow_extent", "different_revision",
    "duplicate_printed_address", "duplicate_official_uri", "malformed_uri",
    "qualified_chapeau", "qualified_work_title", "foreign_root",
])
def test_official_selector_requires_one_unqualified_enacted_instruction(source, defect):
    effect, selection, base = source
    root = deepcopy(selection.source_context.root)
    (extracted,) = root.xpath("//*[@id=$id]", id=selection.extracted_el.get("id"))
    parents = tuple(extracted.iterancestors())
    if defect.startswith("duplicate"):
        other = deepcopy(parents[4])
        (twin,) = other.xpath(".//*[@id=$id]", id=extracted.get("id"))
        twin[1][1][0][1][0].text = "An alternative quoted replacement."
        if defect in {"duplicate_printed_address", "duplicate_official_uri"}:
            attributes = ("id", "DocumentURI", "IdURI") if defect == "duplicate_printed_address" else ("id",)
            for node in other.iter():
                for attribute in attributes:
                    if node.get(attribute):
                        node.set(attribute, node.get(attribute) + "-alias")
            if defect == "duplicate_official_uri":
                other[1][0].text = "999"
        if defect == "duplicate_before":
            parents[4].addprevious(other)
        else:
            parents[4].addnext(other)
    elif defect == "later_start":
        parents[3].set("RestrictStartDate", "2040-04-01")
    elif defect == "narrow_extent":
        parents[3].set("RestrictExtent", "W")
    elif defect == "qualified_chapeau":
        parents[0][0].set("RestrictStartDate", "2040-04-01")
    elif defect == "qualified_work_title":
        parents[4][0].set("RestrictExtent", "W")
    elif defect == "foreign_root":
        root.tag = "{urn:other}Legislation"
    elif defect == "malformed_uri":
        extracted.set("DocumentURI", "https://[unterminated")
    else:
        extracted.set("DocumentURI", extracted.get("DocumentURI").removesuffix("/enacted") + "/2030-01-01")
    with Farchive(str(_ARCHIVE), readonly=True) as archive:
        attempted = select_source_for_effect(
            effect=effect, archive=archive, applicability_mode="effective_date_plus_feed_applied",
            extraction_cache={}, enacted_extraction_cache={}, effect_diagnostics_out=[],
            enacted_xml_loader=lambda *_: ET.tostring(root),
        )
    assert attempted.extracted_el is not None and attempted.source_context.root is not None
    result = _blocked_replay(
        effect, attempted.extracted_el, attempted.source_context.root,
        attempted.source_context.authority_layer, base,
    )
    assert result["rule_id"] == RETAINED_ARTICLE_SCOPE_UNREAD_RULE
    assert "payload" not in result
