"""Tests for the Finland SourceSurfaceBundle builder (Pro r5 Phase 1)."""
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.legal_surface_graph import SourceSpanRef
from lawvm.core.legal_surface_lens import (
    SourceSurfaceUnit,
    SurfaceAnalysisContext,
    SurfaceLensResult,
    source_bytes_of,
)
from lawvm.finland.legal_surface.bundle import (
    build_surface_bundle,
    decode_body_text,
    locate_span,
)

_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"

_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="{_AKN}">
  <act>
    <body>
      <section eId="sec_1">
        <num>1 §</num>
        <content>
          <p>Tata lakia sovelletaan 5 §:ssa tarkoitettuun toimintaan.</p>
          <p>Lisaksi 5 §:ssa saadetaan poikkeuksesta.</p>
        </content>
      </section>
    </body>
  </act>
</akomaNtoso>
""".encode()

def test_decode_body_text_joins_paragraphs() -> None:
    text = decode_body_text(_XML)
    assert "Tata lakia sovelletaan" in text
    assert "Lisaksi 5" in text
    # newline-joined paragraphs => two lines from the two <p> elements
    assert text.count("\n") >= 1


def test_decode_body_text_parse_error_is_empty() -> None:
    assert decode_body_text(b"<not xml") == ""
    assert decode_body_text(b"") == ""


def test_build_surface_bundle_shape() -> None:
    bundle = build_surface_bundle(_XML, "123/2020", surface_time="2020-06-01")
    assert bundle.jurisdiction == "fi"
    assert bundle.subject.work_id == "123/2020"
    assert bundle.subject.surface_time == "2020-06-01"
    assert bundle.subject.scope == {"kind": "whole_work"}
    assert len(bundle.units) == 1
    unit = bundle.units[0]
    assert unit.source_unit_id == "123/2020#body"
    assert unit.work_id == "123/2020"
    # The raw AKN XML is a TYPED unit field (read via ``source_bytes_of``), not a
    # free-form ``metadata["xml_bytes"]`` dict key.
    assert unit.source_bytes == _XML
    assert source_bytes_of(unit) == _XML
    assert "xml_bytes" not in unit.metadata
    # the body source_ref spans the whole raw_text
    assert unit.source_ref.char_start == 0
    assert unit.source_ref.char_end == len(unit.raw_text)


def test_build_surface_bundle_hash_is_content_addressed() -> None:
    b1 = build_surface_bundle(_XML, "123/2020")
    b2 = build_surface_bundle(_XML, "123/2020")
    assert b1.subject.source_bundle_hash == b2.subject.source_bundle_hash
    assert b1.units[0].source_hash == b2.units[0].source_hash


def test_locate_span_repeated_surface_advances_cursor() -> None:
    bundle = build_surface_bundle(_XML, "123/2020")
    unit = bundle.units[0]
    # "5 §:ssa" appears twice; the cursor must map them to distinct offsets.
    ref1, cur1 = locate_span(unit, "5 §:ssa")
    assert ref1 is not None
    ref2, cur2 = locate_span(unit, "5 §:ssa", cursor=cur1)
    assert ref2 is not None
    assert ref2.char_start > ref1.char_start
    # each ref slices back to the exact surface
    assert unit.raw_text[ref1.char_start : ref1.char_end] == "5 §:ssa"
    assert unit.raw_text[ref2.char_start : ref2.char_end] == "5 §:ssa"


def test_locate_span_absent_surface_is_none() -> None:
    bundle = build_surface_bundle(_XML, "123/2020")
    unit = bundle.units[0]
    ref, cur = locate_span(unit, "this text is not present", cursor=0)
    assert ref is None
    assert cur == 0


def test_surface_lens_carriers_snapshot_mapping_views() -> None:
    metadata = {"nested": {"values": [1]}}
    unit = SourceSurfaceUnit(
        source_unit_id="u1",
        work_id="w1",
        address=None,
        raw_text="x",
        source_hash="source-hash",
        source_ref=SourceSpanRef(
            source_unit_id="u1",
            source_hash="source-hash",
            work_id="w1",
            address=None,
            char_start=0,
            char_end=1,
            text_hash="text-hash",
        ),
        metadata=metadata,
    )
    metadata["nested"]["values"].append(2)

    assert isinstance(unit.metadata, FrozenDict)
    assert unit.metadata["nested"]["values"] == (1,)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(unit.metadata, "new", "blocked")

    options = {"nested": {"values": [1]}}
    context = SurfaceAnalysisContext(options=options)
    options["nested"]["values"].append(2)
    assert isinstance(context.options, FrozenDict)
    assert context.options["nested"]["values"] == (1,)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(context.options, "new", "blocked")

    coverage = {"nested": {"count": 1}}
    result = SurfaceLensResult(
        lens_id="test.lens.v0",
        node_seeds=(),
        edge_seeds=(),
        residuals=(),
        diagnostics=(),
        coverage=coverage,
    )
    coverage["nested"]["count"] = 2
    assert isinstance(result.coverage, FrozenDict)
    assert result.coverage["nested"]["count"] == 1
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(result.coverage, "new", "blocked")


def test_surface_lens_map_defaults_are_frozen_dicts() -> None:
    unit = SourceSurfaceUnit(
        source_unit_id="u1",
        work_id="w1",
        address=None,
        raw_text="x",
        source_hash="source-hash",
        source_ref=SourceSpanRef(
            source_unit_id="u1",
            source_hash="source-hash",
            work_id="w1",
            address=None,
            char_start=0,
            char_end=1,
            text_hash="text-hash",
        ),
    )
    context = SurfaceAnalysisContext()
    assert type(unit.metadata) is FrozenDict
    assert unit.metadata == FrozenDict()
    assert type(context.options) is FrozenDict
    assert context.options == FrozenDict()
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, unit.metadata)["injected"] = True
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, context.options)["injected"] = True

def test_surface_lens_carriers_reject_non_string_mapping_keys() -> None:
    metadata = {"nested": {"values": [1]}}
    unit = SourceSurfaceUnit(
        source_unit_id="u1",
        work_id="w1",
        address=None,
        raw_text="x",
        source_hash="source-hash",
        source_ref=SourceSpanRef(
            source_unit_id="u1",
            source_hash="source-hash",
            work_id="w1",
            address=None,
            char_start=0,
            char_end=1,
            text_hash="text-hash",
        ),
        metadata=metadata,
    )
    context = SurfaceAnalysisContext(options={"service": object()})
    result = SurfaceLensResult(
        lens_id="test.lens.v0",
        node_seeds=(),
        edge_seeds=(),
        residuals=(),
        diagnostics=(),
        coverage={"owned": 1},
    )

    with pytest.raises(
        TypeError,
        match=r"SourceSurfaceUnit\.metadata keys must be strings; "
        r"rule_id=legal_surface_lens\.source_unit_metadata_mapping",
    ):
        replace(unit, metadata=cast(Any, {1: "malformed"}))
    with pytest.raises(
        TypeError,
        match=r"SurfaceAnalysisContext\.options keys must be strings; "
        r"rule_id=legal_surface_lens\.analysis_options_mapping",
    ):
        replace(context, options=cast(Any, {1: "malformed"}))
    with pytest.raises(
        TypeError,
        match=r"SurfaceLensResult\.coverage keys must be strings; "
        r"rule_id=legal_surface_lens\.result_coverage_mapping",
    ):
        replace(result, coverage=cast(Any, {1: "malformed"}))
