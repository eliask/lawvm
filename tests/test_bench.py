import argparse
import csv
import json
import os
import warnings
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import Levenshtein
from lxml import etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.effect_lifecycle import EffectRef, SourceInstrumentRef, SourceProvisionRef
from lawvm.core.bench_diff_events import BenchSemanticDiffEventRow
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.bench_run_manifest import (
    FinlandBenchVerificationBindingCode,
    FinlandBenchVerificationBindingStatus,
    FinlandBenchVerificationIdentityCode,
    FinlandBenchVerificationIdentityInputs,
    FinlandBenchVerificationIdentityStatus,
    build_finland_bench_verification_identity,
    compare_finland_bench_verification_identities,
    load_finland_bench_verification_identity,
)
from lawvm.substrate.source import SourceBundleVersion
from lawvm.substrate.verification_identity import (
    CapabilityProfileIdentity,
    CorpusSnapshotIdentity,
    CorpusSourceEntry,
    CorpusSourceEntryManifest,
    ExecutionEnvironmentIdentity,
)
from lawvm.tools import bench
from lawvm.tools import bench_diagnostic_tiers
from lawvm.tools import cli
from lawvm.replay_adjudication import (
    OracleCheckpointGap,
    OracleCommensurabilityStatus,
)
from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode

class _DummyReplay:
    def serialize_text(self) -> str:
        return "foo"


def test_sv_terminal_join_is_event_scoped_and_conservative() -> None:
    blocked_item = SimpleNamespace(
        op_id="blocked-item",
        source_statute="1989/661",
        status=SimpleNamespace(value="BLOCKED_TARGET_BINDING_MISSING"),
        target_address=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "4"),
                ("subsection", "1"),
                ("item", "1"),
            )
        ),
    )
    applied_item = SimpleNamespace(
        op_id="applied-item",
        source_statute="1988/1248",
        action_type="replace",
        status=SimpleNamespace(value="APPLIED_WITH_EXACT_SV_PAYLOAD"),
        target_address=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "4"),
                ("subsection", "1"),
                ("item", "2"),
            )
        ),
    )
    rows = (blocked_item, applied_item)

    item_event = {
        "semantic_path": ["chapter:7", "section:4", "subsection:1", "item:1"]
    }
    assert bench._terminal_rows_for_event(rows, item_event) == (blocked_item,)
    evidence = bench._terminal_evidence_for_event_rows(
        bench._terminal_rows_for_event(rows, item_event)
    )
    assert evidence["operation_terminal_status"] == "BLOCKED_TARGET_BINDING_MISSING"
    assert evidence["fi_effect_occurrence_id"] == "blocked-item"
    applied_event = {
        "semantic_path": ["chapter:7", "section:4", "subsection:1", "item:2"]
    }
    applied_evidence = bench._terminal_evidence_for_event_rows(
        bench._terminal_rows_for_event(rows, applied_event)
    )
    assert applied_evidence["sv_payload_binding_status"] == "proved"

    # A parent event has no child target owner; a mixed history never gets a
    # priority-selected winner that would smear one operation across siblings.
    parent_event = {"semantic_path": ["chapter:7", "section:4"]}
    assert bench._terminal_rows_for_event(rows, parent_event) == ()
    assert bench._terminal_evidence_for_event_rows((blocked_item, applied_item)) == {}

    source_missing_item = SimpleNamespace(
        op_id="source-missing-item",
        source_statute="2006/148",
        status=SimpleNamespace(value="BLOCKED_SV_SOURCE_MISSING"),
        target_address=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "4"),
                ("subsection", "1"),
                ("item", "3"),
            )
        ),
    )
    mixed_source_evidence = bench._terminal_evidence_for_event_rows(
        (source_missing_item, applied_item)
    )
    assert mixed_source_evidence["operation_terminal_status"] == (
        "MIXED_BLOCKED_SV_SOURCE_MISSING"
    )
    assert mixed_source_evidence["sv_payload_binding_status"] == "proved"

    payload_free_item = SimpleNamespace(
        op_id="payload-free-item",
        source_statute="2011/40",
        action_type="repeal",
        status=SimpleNamespace(value="APPLIED_PAYLOAD_FREE"),
        target_address=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "4"),
                ("subsection", "1"),
                ("item", "3"),
            )
        ),
    )
    mixed_applied_evidence = bench._terminal_evidence_for_event_rows(
        (applied_item, payload_free_item)
    )
    assert mixed_applied_evidence["operation_terminal_status"] == (
        "MIXED_APPLIED_TERMINAL_HISTORY"
    )
    assert mixed_applied_evidence["fi_effect_occurrence_id"] == (
        "applied-item|payload-free-item"
    )
    assert "operation_action_type" not in mixed_applied_evidence

    unknown_status_item = SimpleNamespace(
        op_id="unknown-status-item",
        source_statute="2012/91",
        status=SimpleNamespace(value="LEGACY_BLOCKED_PAYLOAD_MISSING_NOTE"),
        target_address=LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "4"),
                ("subsection", "1"),
                ("item", "4"),
            )
        ),
    )
    unknown_evidence = bench._terminal_evidence_for_event_rows(
        (unknown_status_item,)
    )
    assert unknown_evidence["operation_terminal_status"] == (
        "LEGACY_BLOCKED_PAYLOAD_MISSING_NOTE"
    )
    assert unknown_evidence["sv_target_binding_status"] == "unresolved"
    assert unknown_evidence["sv_payload_binding_status"] == "unresolved"


def test_sv_editorial_event_attribution_owns_tombstone_observation() -> None:
    event = {
        "kind": "editorial_repeal_notice",
        "semantic_path": ["section:4", "subsection:2"],
    }

    assert bench._editorial_event_attribution(event, language="sv") == (
        ("SV_TOMBSTONE_PRESENTATION",),
        0,
        0,
    )
    assert bench._editorial_event_attribution(event, language="fi") == (
        (),
        0,
        0,
    )

    empty_shell = {
        "kind": "unit_missing_right",
        "semantic_path": ["chapter:6", "section:45", "subsection:4"],
        "left_text": "",
        "right_text": "",
    }
    assert bench._editorial_event_attribution(empty_shell, language="sv") == (
        ("SV_TOMBSTONE_PRESENTATION",),
        0,
        0,
    )


def test_sv_source_effect_join_requires_exact_typed_terminal_target() -> None:
    instrument = SourceInstrumentRef(instrument_id="2011/250", effective="2011-04-01")
    effect = EffectRef(
        effect_id="effect-1",
        source_instrument=instrument,
        target_statute="2009/1182",
        target_address=LegalAddress(path=(("section", "1"),)),
        source_provision=SourceProvisionRef(instrument=instrument, span_id="formula-1"),
    )
    terminal = SimpleNamespace(
        source_statute="2011/250",
        target_address=LegalAddress(path=(("section", "1"),)),
    )
    assert bench._source_effect_witnesses_for_event(
        source_effects=(effect,),
        terminal_rows=(terminal,),
        work_id="2009/1182",
    ) == (effect,)
    wrong_target = SimpleNamespace(
        source_statute="2011/250",
        target_address=LegalAddress(path=(("section", "2"),)),
    )
    assert bench._source_effect_witnesses_for_event(
        source_effects=(effect,),
        terminal_rows=(wrong_target,),
        work_id="2009/1182",
    ) == ()


def test_sv_source_effect_join_bridges_typed_paragraph_aliases() -> None:
    """Core paragraph names and FI comparison item names share one path seam."""

    instrument = SourceInstrumentRef(instrument_id="2007/180", effective="2007-02-22")
    effect = EffectRef(
        effect_id="effect-dotted",
        source_instrument=instrument,
        target_statute="2002/1000",
        target_address=LegalAddress(
            path=(
                ("section", "1"),
                ("subsection", "3"),
                ("paragraph", "3"),
                ("subparagraph", "2"),
            )
        ),
        source_provision=SourceProvisionRef(instrument=instrument, span_id="formula-1"),
    )
    terminal = SimpleNamespace(
        source_statute="2007/180",
        target_address=LegalAddress(
            path=(
                ("section", "1"),
                ("subsection", "3"),
                ("item", "3"),
                ("subitem", "2"),
            )
        ),
    )

    assert bench._source_effect_witnesses_for_event(
        source_effects=(effect,),
        terminal_rows=(terminal,),
        work_id="2002/1000",
    ) == (effect,)


def test_sv_source_effect_join_bridges_omitted_chapter_wrapper() -> None:
    """A section-relative event still joins a chapter-scoped typed effect."""

    instrument = SourceInstrumentRef(instrument_id="2011/40", effective="2011-01-13")
    effect = EffectRef(
        effect_id="effect-repeal-chapter-wrapper",
        source_instrument=instrument,
        target_statute="2007/508",
        target_address=LegalAddress(
            path=(
                ("chapter", "1"),
                ("section", "48"),
                ("subsection", "2"),
            )
        ),
        source_provision=SourceProvisionRef(instrument=instrument, span_id="repeal-48-2"),
    )
    assert bench._source_effect_witnesses_for_event(
        source_effects=(effect,),
        terminal_rows=(),
        work_id="2007/508",
        event={"semantic_path": ["section:48", "subsection:2"]},
        section_key="chapter:7/section:48",
    ) == (effect,)
def test_sv_base_source_candidate_scope_alignment_is_conservative() -> None:
    instrument = SourceInstrumentRef(instrument_id="1993/1289", effective="1994-06-28")
    section_effect = EffectRef(
        effect_id="effect-section-6",
        source_instrument=instrument,
        target_address=LegalAddress(
            path=(("chapter", "7"), ("section", "6")),
        ),
    )
    child_effect = EffectRef(
        effect_id="effect-subsection-2",
        source_instrument=instrument,
        target_address=LegalAddress(
            path=(("chapter", "7"), ("section", "6"), ("subsection", "2")),
        ),
    )
    abbreviated_section = ("section:6", "subsection:2")
    assert bench._source_effect_touches_event_path(section_effect, abbreviated_section)
    assert not bench._source_effect_touches_event_path(
        child_effect,
        ("section:6", "heading"),
    )
    # A sibling descendant must not be treated as the same unit merely because
    # its section wrapper is abbreviated in the event path.
    sibling_effect = EffectRef(
        effect_id="effect-subsection-3",
        source_instrument=instrument,
        target_address=LegalAddress(
            path=(("chapter", "7"), ("section", "6"), ("subsection", "3")),
        ),
    )
    assert not bench._source_effect_touches_event_path(
        sibling_effect,
        abbreviated_section,
    )


def test_sv_base_source_candidate_ignores_temporal_projection_wildcard() -> None:
    """A commencement projection is metadata, not a wording target."""

    instrument = SourceInstrumentRef(instrument_id="1997/199", effective="2001-05-01")
    temporal_effect = EffectRef(
        effect_id="effect-temporal-projection",
        source_instrument=instrument,
        target_address=None,
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="commence-1997-199",
            rule_id="fi.temporal_event.lifecycle_projection",
        ),
    )

    assert not bench._source_effect_touches_event_path(
        temporal_effect,
        ("section:3", "subsection:1"),
    )


def test_sv_source_effect_join_keeps_payload_free_repeal_witness_without_terminal_row() -> None:
    """A typed repeal effect still owns comparison evidence without SV payload."""

    instrument = SourceInstrumentRef(instrument_id="2011/535", effective="2012-01-01")
    effect = EffectRef(
        effect_id="effect-repeal-section-16",
        source_instrument=instrument,
        target_statute="2002/197",
        target_address=LegalAddress(
            path=(("chapter", "3"), ("section", "16")),
        ),
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="repeal-16",
            rule_id="fi.legal_operation.repeal_effect_declaration",
        ),
    )

    assert bench._source_effect_witnesses_for_event(
        source_effects=(effect,),
        terminal_rows=(),
        work_id="2002/197",
        event={"semantic_path": ["section:16"]},
        section_key="chapter:3/section:16",
    ) == (effect,)

    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="2011/535",
        detail={
            "code": "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            "target_path": (("chapter", "3"), ("section", "16")),
        },
    )
    assert bench._source_pathology_codes_for_event(
        {"semantic_path": ["section:16"]},
        (finding,),
        (),
        section_key="chapter:3/section:16",
        work_id="2002/197",
        source_effects=(effect,),
    ) == ("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",)


def test_sv_terminal_section_key_rejects_source_shape() -> None:
    address = LegalAddress(path=(("chapter", "7kap"), ("section", "4")))

    assert bench._terminal_section_key(address) == ""
    assert bench._comparison_event_full_path(
        {"semantic_path": ["chapter:7kap", "section:4"]}
    ) == ()


def test_sv_source_pathology_join_uses_typed_target_path() -> None:
    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="1994/328",
        detail={
            "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "target_path": (("chapter", "3"), ("section", "13")),
        },
    )
    event = {
        "semantic_path": ["chapter:3", "section:13", "subsection:4"],
    }
    row = SimpleNamespace(source_statute="1994/328")

    assert bench._source_pathology_codes_for_event(event, (finding,), (row,)) == (
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
    )


def test_sv_source_pathology_join_does_not_smear_unrelated_target() -> None:
    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="1994/328",
        detail={
            "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "target_path": (("chapter", "3"), ("section", "13")),
        },
    )
    event = {"semantic_path": ["chapter:3", "section:14"]}
    row = SimpleNamespace(source_statute="1994/328")

    assert bench._source_pathology_codes_for_event(event, (finding,), (row,)) == ()


def test_sv_source_pathology_join_requires_exact_terminal_source_owner() -> None:
    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="1994/328",
        detail={
            "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
            "target_path": (("chapter", "3"), ("section", "13")),
        },
    )
    event = {"semantic_path": ["chapter:3", "section:13", "subsection:4"]}

    # A matching path without the exact source-owner row is not enough to
    # attach a pathology finding to a comparison event.
    assert bench._source_pathology_codes_for_event(event, (finding,), ()) == ()


def test_sv_source_pathology_join_projects_canonical_owner_prefix() -> None:
    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="2007/923",
        detail={
            "code": "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            "target_path": (
                ("chapter", "1"),
                ("section", "4"),
                ("subsection", "1"),
            ),
        },
    )
    event = {
        "semantic_path_parts": [
            {"kind": "section", "label": "4"},
            {"kind": "subsection", "label": "1"},
            {"kind": "item", "label": "2"},
        ],
    }
    row = SimpleNamespace(source_statute="2007/923", op_id="op_14")

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (row,),
        section_key="chapter:1/section:4",
    ) == ("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",)


def test_sv_expression_projection_join_uses_typed_operation_source_address() -> None:
    finding = SimpleNamespace(
        kind="ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION",
        source_statute="1993/1569",
        detail={
            "status": "proved",
            "operation_source_address": "section:94",
            "proof_refs": (
                "fi.expression_payload.nested_numeric_subsection_projection.v1",
            ),
        },
    )
    event = {
        "semantic_path": ["section:94", "subsection:1"],
    }
    row = SimpleNamespace(source_statute="1993/1569", op_id="op-94")

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (row,),
        section_key="chapter:6/section:94",
    ) == (
        "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
    )


def test_sv_expression_projection_join_preserves_live_projection_status() -> None:
    """The production finding carrier uses ``projection_status``."""

    finding = SimpleNamespace(
        kind="ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION",
        source_statute="1993/1569",
        detail={
            "projection_status": "proved",
            "operation_source_address": "section:94",
            "proof_refs": (
                "fi.expression_payload.nested_numeric_subsection_projection.v1",
            ),
        },
    )
    event = {
        "semantic_path": ["section:94", "subsection:1"],
    }
    row = SimpleNamespace(source_statute="1993/1569", op_id="op-94")

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (row,),
        section_key="chapter:6/section:94",
    ) == (
        "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
    )


def test_sv_expression_pair_contradiction_join_uses_missing_section_labels() -> None:
    """A multi-section FI/SV source contradiction joins only named sections."""

    finding = SimpleNamespace(
        kind="SOURCE.EXPRESSION_PAIR_CONTRADICTION",
        source_statute="1992/172",
        detail={
            "missing_payload_section_labels": ["3", "4", "6"],
        },
    )
    row = SimpleNamespace(source_statute="1992/172", op_id="op-4")

    matching_event = {
        "semantic_path": ["section:4", "heading"],
    }
    assert bench._source_pathology_codes_for_event(
        matching_event,
        (finding,),
        (row,),
        section_key="section:4",
    ) == ("SOURCE.EXPRESSION_PAIR_CONTRADICTION",)

    non_matching_event = {
        "semantic_path": ["section:5", "heading"],
    }
    assert bench._source_pathology_codes_for_event(
        non_matching_event,
        (finding,),
        (row,),
        section_key="section:5",
    ) == ()


def test_sv_source_pathology_join_maps_paragraph_to_semantic_item_exactly() -> None:
    """Source ``paragraph`` witnesses align to semantic ``item`` nodes only."""

    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="2013/277",
        detail={
            "code": "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            "target_path": (
                ("chapter", "1"),
                ("section", "1a"),
                ("subsection", "1"),
                ("paragraph", "1"),
            ),
        },
    )
    row = SimpleNamespace(source_statute="2013/277", op_id="op-1")

    matching_event = {
        "semantic_path": [
            "chapter:1",
            "section:1a",
            "subsection:1",
            "item:1",
        ]
    }
    assert bench._source_pathology_codes_for_event(
        matching_event, (finding,), (row,)
    ) == ("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",)

    sibling_event = {
        "semantic_path": [
            "chapter:1",
            "section:1a",
            "subsection:1",
            "item:13",
        ]
    }
    assert bench._source_pathology_codes_for_event(
        sibling_event, (finding,), (row,)
    ) == ()


def test_sv_source_pathology_join_accepts_exact_typed_operation_owner() -> None:
    finding = SimpleNamespace(
        kind="ELAB.SOURCE_PATHOLOGY",
        source_statute="2005/448",
        detail={
            "code": "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            "op_id": "op_15",
        },
    )
    event = {"semantic_path": ["section:4", "subsection:5"]}
    row = SimpleNamespace(source_statute="2005/448", op_id="op_15")

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (row,),
        section_key="chapter:1/section:4",
    ) == ("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",)

    wrong_source_row = SimpleNamespace(source_statute="2007/923", op_id="op_15")
    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (wrong_source_row,),
        section_key="chapter:1/section:4",
    ) == ()


def test_sv_base_source_pathology_joins_by_work_id_without_terminal_rows() -> None:
    finding = SimpleNamespace(
        kind="SCAN.XML_INGEST_POSITIONAL_LABEL",
        source_statute="2002/1000",
        detail={
            "code": "SCAN.XML_INGEST_POSITIONAL_LABEL",
            "path": (("chapter", "1"), ("section", "1")),
        },
    )
    event = {"semantic_path": ["chapter:1", "section:1"]}

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="chapter:1/section:1",
        work_id="2002/1000",
    ) == ("SCAN.XML_INGEST_POSITIONAL_LABEL",)
    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="chapter:1/section:1",
        work_id="2007/923",
    ) == ()


def test_sv_base_path_projection_accepts_typed_token_paths() -> None:
    finding = SimpleNamespace(
        kind="BASE_DUPLICATE_NUM_CONTENT_RECOVERED",
        source_statute="2002/1000",
        detail={
            "path": ("body:?", "hcontainer:?", "section:1", "subsection:1"),
        },
    )
    event = {
        "semantic_path": ["section:1", "subsection:1", "item:2"],
    }

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="section:1",
        work_id="2002/1000",
    ) == ("BASE_DUPLICATE_NUM_CONTENT_RECOVERED",)


def test_sv_label_eid_path_projection_uses_section_address() -> None:
    finding = SimpleNamespace(
        kind="LABEL_EID_DIVERGENCE",
        source_statute="2002/1000",
        detail={"section_address": "section:1/subsection:1"},
    )
    event = {"semantic_path": ["section:1", "subsection:1", "item:2"]}

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="section:1",
        work_id="2002/1000",
    ) == ("LABEL_EID_DIVERGENCE",)


def test_sv_chapter_source_pathology_joins_relative_event_path() -> None:
    finding = SimpleNamespace(
        kind="SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE",
        source_statute="",
        detail={"chapter_label": "4"},
    )
    event = {"semantic_path": ["section:22"]}

    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="chapter:4/section:22",
        work_id="1982/182",
    ) == ("SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE",)
    assert bench._source_pathology_codes_for_event(
        event,
        (finding,),
        (),
        section_key="chapter:5/section:22",
        work_id="1982/182",
    ) == ()


def test_bench_comparison_text_prefers_materialized_pit_ir() -> None:
    fold_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.CONTENT, text="expired"),))
    materialized_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.CONTENT, text="live"),))
    master = SimpleNamespace(
        ir=fold_ir,
        materialized_state=SimpleNamespace(ir=materialized_ir),
        serialize_text=lambda: "expired",
    )

    assert bench._comparison_text(master) == "live"


def test_bench_levenshtein_text_preserves_replay_serializer_surface() -> None:
    fold_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.CONTENT, text="fold"),))
    materialized_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.CONTENT, text="live"),))
    master = SimpleNamespace(
        ir=fold_ir,
        materialized_state=SimpleNamespace(ir=materialized_ir),
        serialize_text=lambda: "historical replay text",
    )

    assert bench._comparison_text(master) == "live"
    assert bench._levenshtein_comparison_text(master) == "historical replay text"


def test_bench_comparison_text_prunes_timeline_inactive_sections() -> None:
    expired_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="25b",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="expired temporary"),),
    )
    live_section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="live permanent"),),
    )
    materialized_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="7",
                children=(expired_section,),
            ),
            live_section,
        ),
    )
    master = SimpleNamespace(
        ir=materialized_ir,
        materialized_state=SimpleNamespace(ir=materialized_ir),
        products=SimpleNamespace(materialization_spec=SimpleNamespace(as_of="2026-01-01")),
        timelines={
            LegalAddress(path=(("chapter", "7"), ("section", "25b"))): ProvisionTimeline(
                address=LegalAddress(path=(("chapter", "7"), ("section", "25b"))),
                versions=[
                    ProvisionVersion(
                        effective="2020-01-01",
                        expires="2021-01-01",
                        content=expired_section,
                    )
                ],
            ),
            LegalAddress(path=(("section", "1"),)): ProvisionTimeline(
                address=LegalAddress(path=(("section", "1"),)),
                versions=[
                    ProvisionVersion(
                        effective="2020-01-01",
                        content=live_section,
                    )
                ],
            ),
        },
        serialize_text=lambda: "expired temporary live permanent",
    )

    comparison = bench._comparison_text(master)

    assert comparison == "live permanent"


def test_bench_levenshtein_ratio_helper_matches_python_levenshtein() -> None:
    pairs = (
        ("", ""),
        ("abc", ""),
        ("abc", "abc"),
        ("abc", "axc"),
        ("momentti kumotaan", "momentti muutetaan"),
    )

    for left, right in pairs:
        assert bench._levenshtein_ratio(left, right) == pytest.approx(
            Levenshtein.ratio(left, right)
        )


def test_fi_bench_worker_count_defaults_to_bounded_cpu_count(monkeypatch) -> None:
    monkeypatch.setattr(bench.os, "cpu_count", lambda: 32)
    assert bench._fi_bench_worker_count(argparse.Namespace(parallel=None)) == 16

    monkeypatch.setattr(bench.os, "cpu_count", lambda: 8)
    assert bench._fi_bench_worker_count(argparse.Namespace(parallel=None)) == 8

    monkeypatch.setattr(bench.os, "cpu_count", lambda: None)
    assert bench._fi_bench_worker_count(argparse.Namespace(parallel=None)) == 1


def test_fi_bench_worker_count_uses_explicit_parallel() -> None:
    assert bench._fi_bench_worker_count(argparse.Namespace(parallel=3)) == 3


def test_fi_bench_worker_count_rejects_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        bench._fi_bench_worker_count(argparse.Namespace(parallel=0))

    assert raised.value.code == 2
    assert "--parallel must be a positive integer" in capsys.readouterr().err


def test_fi_bench_banner_reports_worker_count() -> None:
    banner = bench._format_bench_run_banner(
        statute_count=3545,
        label="run_test",
        mode="official_consolidation",
        workers=16,
        section_score_mode=False,
        fast_mode=False,
        text_scores=True,
        diagnostic_replay=False,
    )

    assert "workers=16" in banner
    assert "[quiet-replay]" in banner


def test_fi_bench_pool_prefers_inherited_fork_context_when_available() -> None:
    import multiprocessing as mp
    from datetime import date

    kwargs = bench._fi_bench_pool_kwargs(date(2026, 8, 4))
    if "fork" in mp.get_all_start_methods():
        assert kwargs["mp_context"].get_start_method() == "fork"
    assert kwargs["initargs"] == ("2026-08-04",)


def test_save_run_preserves_non_scored_status_labels(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)

    path = bench._save_run(
        [
            (1, "1987/182", -1.0, "NO_TRUTH", 0.5),
            (1, "2000/1", -1.0, "RuntimeError('boom')", 0.1),
        ],
        label="run_test",
        timestamp="2026-06-19T06:45:00",
        lev_sims={"1987/182": -1.0, "2000/1": -1.0},
    )

    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert rows[0]["similarity"] == "NO_TRUTH"
    assert rows[0]["lev_similarity"] == "NO_TRUTH"
    assert rows[0]["status"] == "NO_TRUTH"
    assert rows[1]["similarity"] == "ERR"
    assert rows[1]["lev_similarity"] == "ERR"
    assert rows[1]["status"] == "RuntimeError('boom')"


def test_finland_bench_manifest_conserves_scored_and_crash_rows(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    results = [
        (1, "1987/182", -1.0, "NO_TRUTH", 0.5),
        (2, "2000/1", -1.0, "RuntimeError('boom')", 0.1),
        (3, "2001/1", 0.8, "OK", 0.2),
    ]
    dispositions = bench._finland_bench_run_dispositions(
        results,
        lev_sims={"2001/1": 0.9},
        replay_elapsed={"2001/1": 0.3},
    )
    path = bench._write_bench_run_manifest(
        run_path=tmp_path / "run.csv",
        label="run_test",
        timestamp="2026-06-19T06:45:00",
        mode="official_consolidation",
        lang="sv",
        corpus_path="data/finland/bench_corpus_sv.csv",
        selection_as_of="2026-06-19",
        source_archive_path="data/finlex.farchive",
        lock_path="uv.lock",
        dispositions=dispositions,
    )

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == "lawvm.finland_bench_manifest.v3"
    assert payload["unit_count"] == 3
    assert payload["selection_as_of"] == "2026-06-19"
    assert [row["bench_status"] for row in payload["dispositions"]] == [
        "no_truth",
        "crash",
        "scored",
    ]
    assert payload["dispositions"][1]["raw_status"] == "RuntimeError('boom')"
    assert payload["verification_identity"]["status"] == "missing"
    assert {
        row["code"] for row in payload["verification_identity"]["residuals"]
    } >= {
        FinlandBenchVerificationIdentityCode.CONTEXT_NOT_SUPPLIED.value,
        FinlandBenchVerificationIdentityCode.CORPUS_SNAPSHOT_MISSING.value,
        FinlandBenchVerificationIdentityCode.SOURCE_BUNDLE_MISSING.value,
    }


def test_gb5_runner_execution_environment_owner_uses_explicit_inputs() -> None:
    repository_root = Path(__file__).resolve().parents[1]

    environment = bench._build_runner_execution_environment_identity(
        repository_root=repository_root,
        lock_path="uv.lock",
    )

    assert environment.repository_tree_root.startswith("sha256:")
    assert environment.dependency_lock_root.startswith("sha256:")
    assert environment.git_commit
    assert environment.dirty_diff_root == "clean" or environment.dirty_diff_root.startswith(
        "sha256:"
    )
    assert environment.environment_profile_id == "fi.bench.runner.execution_environment.v1"


def test_gb5_runner_environment_flows_into_manifest_without_other_owners(
    tmp_path,
) -> None:
    path = bench._write_bench_run_manifest(
        run_path=tmp_path / "run.csv",
        label="runner-environment-only",
        timestamp="2026-06-19T06:45:00",
        mode="official_consolidation",
        lang="fi",
        corpus_path="missing-corpus.csv",
        selection_as_of="2026-06-19",
        source_archive_path="missing-archive.farchive",
        lock_path="uv.lock",
        dispositions=(),
        repository_root=Path(__file__).resolve().parents[1],
    )

    payload = json.loads(path.read_text(encoding="utf-8"))
    codes = {row["code"] for row in payload["verification_identity"]["residuals"]}
    assert FinlandBenchVerificationIdentityCode.EXECUTION_ENVIRONMENT_MISSING.value not in codes
    assert payload["verification_identity"]["status"] == "missing"


def test_gb5_runner_environment_failure_remains_typed_missing(tmp_path) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        path = bench._write_bench_run_manifest(
            run_path=tmp_path / "run.csv",
            label="runner-environment-missing",
            timestamp="2026-06-19T06:45:00",
            mode="official_consolidation",
            lang="fi",
            corpus_path="missing-corpus.csv",
            selection_as_of="2026-06-19",
            source_archive_path="missing-archive.farchive",
            lock_path="uv.lock",
            dispositions=(),
            repository_root=tmp_path / "not-a-repository",
        )

    payload = json.loads(path.read_text(encoding="utf-8"))
    codes = {row["code"] for row in payload["verification_identity"]["residuals"]}
    assert FinlandBenchVerificationIdentityCode.EXECUTION_ENVIRONMENT_MISSING.value in codes
    assert any(
        bench.BenchExecutionEnvironmentUnavailable.rule_id in str(item.message)
        for item in caught
    )


def _bench_identity_inputs(
    *,
    selection_policy_id: str = "selection.fi.archival_exact.v1",
) -> FinlandBenchVerificationIdentityInputs:
    def digest(letter: str) -> str:
        return "sha256:" + letter * 64

    entries = CorpusSourceEntryManifest(
        manifest_label="fi.bench.entries.v1",
        entries=(
            CorpusSourceEntry(
                source_key="fi:act:2023/127",
                source_role="affected",
                relative_path="fi/2023/127.xml",
                raw_witness_hash=digest("a"),
                byte_length=11,
            ),
            CorpusSourceEntry(
                source_key="fi:act:2026/87",
                source_role="amendment",
                relative_path="fi/2026/87.xml",
                raw_witness_hash=digest("b"),
                byte_length=13,
            ),
        ),
    )
    return FinlandBenchVerificationIdentityInputs(
        corpus_snapshot=CorpusSnapshotIdentity.from_manifest(
            corpus_id="fi:bench:fixture.v1",
            jurisdiction="fi",
            manifest=entries,
            archive_container_witness_hash=digest("c"),
            archive_format_version="farchive.v2",
            acquisition_version="acquisition.fi.v4",
            importer_version="importer.fi.v7",
            normalization_profile="normalize.fi.v3",
            extraction_profile="extract.fi.akn.v2",
            selection_policy_id=selection_policy_id,
        ),
        source_bundle_version=SourceBundleVersion(
            corpus_version="fi:bench:fixture.v1",
            built_under_source_policy="archival_exact",
            checkable_under_source_policy="archival_exact",
            manifestation_ids=(),
            source_unit_ids=(),
            correction_event_ids=(),
        ),
        execution_environment=ExecutionEnvironmentIdentity(
            repository_tree_root=digest("d"),
            git_commit="4859684c12fdd89972064ea3066b4af74c6f3502",
            dirty_diff_root="clean",
            dependency_lock_root=digest("e"),
            python_abi="cp314",
            interpreter_implementation="cpython",
            platform="linux-x86_64",
            environment_profile_id="lawvm.test.clean.v1",
        ),
        capability_profile=CapabilityProfileIdentity(
            jurisdiction="fi",
            capability_profile_id="fi.replay.historical.strict.v1",
            profile_root=digest("f"),
            registry_root=digest("0"),
        ),
        checker_profile_id="checker.l1.structure.v1",
        checker_profile_root=digest("1"),
        selection_policy_id=selection_policy_id,
        verification_scope="fi:bench:fixture.v1",
    )


def test_finland_bench_verification_identity_recomputes_run_id() -> None:
    account = build_finland_bench_verification_identity(
        run_label="identity-test",
        inputs=_bench_identity_inputs(),
    )

    assert account.status is FinlandBenchVerificationIdentityStatus.COMPLETE
    assert account.run_identity is not None
    assert account.verification_run_id is not None
    assert account.residuals == ()
    assert "valid" not in account.to_dict()
    assert "authorized" not in account.to_dict()
    assert account.account_root.startswith("sha256:")


def test_finland_bench_verification_identity_retains_policy_mismatch() -> None:
    inputs = _bench_identity_inputs(selection_policy_id="selection.fi.other.v1")
    mismatched = FinlandBenchVerificationIdentityInputs(
        corpus_snapshot=inputs.corpus_snapshot,
        source_bundle_version=inputs.source_bundle_version,
        execution_environment=inputs.execution_environment,
        capability_profile=inputs.capability_profile,
        checker_profile_id=inputs.checker_profile_id,
        checker_profile_root=inputs.checker_profile_root,
        selection_policy_id="selection.fi.unrelated.v1",
        verification_scope=inputs.verification_scope,
    )
    account = build_finland_bench_verification_identity(
        run_label="identity-mismatch",
        inputs=mismatched,
    )

    assert account.status is FinlandBenchVerificationIdentityStatus.MISMATCH
    assert account.run_identity is None
    assert {
        residual.code for residual in account.residuals
    } == {FinlandBenchVerificationIdentityCode.SELECTION_POLICY_MISMATCH}


def test_finland_bench_verification_identity_missing_context_is_typed() -> None:
    account = build_finland_bench_verification_identity(
        run_label="identity-missing",
        inputs=FinlandBenchVerificationIdentityInputs(
            corpus_snapshot=None,
            source_bundle_version=None,
            execution_environment=None,
            capability_profile=None,
            checker_profile_id=None,
            checker_profile_root=None,
            selection_policy_id=None,
            verification_scope=None,
        ),
    )

    assert account.status is FinlandBenchVerificationIdentityStatus.MISSING
    assert account.run_identity is None
    assert len(account.residuals) == 9
    assert len({residual.residual_id for residual in account.residuals}) == 9


def test_gb5_binding_matches_context_with_different_display_labels() -> None:
    left = build_finland_bench_verification_identity(
        run_label="run-left",
        inputs=_bench_identity_inputs(),
    )
    right = build_finland_bench_verification_identity(
        run_label="run-right",
        inputs=_bench_identity_inputs(),
    )

    binding = compare_finland_bench_verification_identities(
        left=left,
        right=right,
        left_label="run-left",
        right_label="run-right",
    )

    assert binding.status is FinlandBenchVerificationBindingStatus.MATCH
    assert binding.residuals == ()
    assert binding.left_verification_run_id != binding.right_verification_run_id
    assert "valid" not in binding.to_dict()
    assert "current" not in binding.to_dict()
    assert "certified" not in binding.to_dict()


def test_gb5_binding_retains_identity_component_mismatch() -> None:
    left = build_finland_bench_verification_identity(
        run_label="run-left",
        inputs=_bench_identity_inputs(),
    )
    right = build_finland_bench_verification_identity(
        run_label="run-right",
        inputs=_bench_identity_inputs(selection_policy_id="selection.fi.other.v1"),
    )

    binding = compare_finland_bench_verification_identities(
        left=left,
        right=right,
        left_label="run-left",
        right_label="run-right",
    )

    assert binding.status is FinlandBenchVerificationBindingStatus.MISMATCH
    assert {
        residual.code for residual in binding.residuals
    } >= {
        FinlandBenchVerificationBindingCode.CORPUS_SNAPSHOT_MISMATCH,
        FinlandBenchVerificationBindingCode.SELECTION_POLICY_MISMATCH,
    }
    assert all(residual.left != residual.right for residual in binding.residuals)


def test_gb5_binding_retains_missing_manifest_or_identity() -> None:
    right = build_finland_bench_verification_identity(
        run_label="run-right",
        inputs=_bench_identity_inputs(),
    )
    binding = compare_finland_bench_verification_identities(
        left=None,
        right=right,
        left_label="run-left",
        right_label="run-right",
        left_manifest_available=False,
    )

    assert binding.status is FinlandBenchVerificationBindingStatus.MISSING
    assert {
        residual.code for residual in binding.residuals
    } == {FinlandBenchVerificationBindingCode.LEFT_MANIFEST_MISSING}


def test_gb5_manifest_identity_loader_recomputes_account_root(tmp_path) -> None:
    identity = build_finland_bench_verification_identity(
        run_label="run-loader",
        inputs=_bench_identity_inputs(),
    )
    path = tmp_path / "run.manifest.json"
    path.write_text(
        json.dumps({"verification_identity": identity.to_dict()}),
        encoding="utf-8",
    )

    loaded = load_finland_bench_verification_identity(path)

    assert loaded == identity


def test_gb5_compare_display_consumes_saved_manifest_binding(monkeypatch, tmp_path, capsys) -> None:
    identities = {
        "left": build_finland_bench_verification_identity(
            run_label="left",
            inputs=_bench_identity_inputs(),
        ),
        "right": build_finland_bench_verification_identity(
            run_label="right",
            inputs=_bench_identity_inputs(selection_policy_id="selection.fi.other.v1"),
        ),
    }
    paths = {label: tmp_path / f"20260814_{label}.csv" for label in identities}
    for label, identity in identities.items():
        paths[label].with_suffix(".manifest.json").write_text(
            json.dumps({"verification_identity": identity.to_dict()}),
            encoding="utf-8",
        )
    monkeypatch.setattr(bench, "_run_path_by_label", lambda label: paths[label])
    monkeypatch.setattr(bench, "_load_run_by_label", lambda _label: [("2000/1", 1.0)])

    bench._show_compare("left", "right")

    output = capsys.readouterr().out
    assert "Verification identity: mismatch" in output
    assert "GB5.CORPUS_SNAPSHOT_MISMATCH" in output


@pytest.mark.parametrize(
    "status",
    ["SV_ORACLE_OLDER", "SV_ORACLE_NEWER", "KEEPER_VERSION_SKEW", "NO_COMMENSURATE_ORACLE"],
)
def test_sv_noncommensurable_statuses_are_not_contract_crashes(status: str) -> None:
    from lawvm.core.bench_contract import BenchStatus

    assert bench._fi_status_to_bench_status(status) is BenchStatus.ORACLE_STALE


def test_typed_selection_blocker_is_not_reported_as_bench_crash(monkeypatch) -> None:
    """A governed source frontier remains visible without becoming an ERR row."""

    from lawvm.finland.amendment_selection import AmendmentSourcePathology
    from lawvm.finland.replay_pipeline import BlockingAmendmentSelectionResiduals
    from lawvm.core.bench_contract import BenchStatus

    residual = AmendmentSourcePathology(
        rule_id="fi_cross_act_commencement_target_unqualified",
        family="temporal_recovery",
        phase="acquisition",
        reason="annex target is not source-qualified",
        amendment_id="2000/588",
        blocking=True,
        source_snippet="liitteen 3 kohdan 1 voimaantulosäännös",
    )
    blocker = BlockingAmendmentSelectionResiduals((residual,))
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda *args, **kwargs: (_ for _ in ()).throw(blocker),
    )

    sid, text_sim, section_sim, status, diagnostics = (
        bench._section_score_with_warning_summary("1998/238")
    )

    assert sid == "1998/238"
    assert text_sim == -1.0
    assert section_sim == -1.0
    assert status == "BLOCKED_RESIDUAL"
    assert diagnostics["bench_blocked_residual:fi_cross_act_commencement_target_unqualified"] == 1
    assert bench._fi_status_to_bench_status(status) is BenchStatus.BLOCKED_RESIDUAL


def test_score_one_defaults_to_fast_replay(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_replay_xml(sid: str, mode: str = "official_consolidation", **kwargs):
        seen["sid"] = sid
        seen["mode"] = mode
        seen.update(kwargs)
        return _DummyReplay()

    monkeypatch.setattr(bench, "replay_xml", fake_replay_xml)
    monkeypatch.setattr(bench, "_structural_sim", lambda _sid, _master: (1.0, {}))

    sid, sim, status = bench._score_one("2000/1")

    assert (sid, sim, status) == ("2000/1", 1.0, "OK")
    assert seen["quiet"] is True
    assert seen["build_full_products"] is True
    assert seen["include_attachment_supplements"] is False
    assert seen["oracle_selector"] == bench._BENCH_CONSOLIDATED_SELECTOR


def test_diagnostic_replay_enables_timeline_invariants_env(monkeypatch) -> None:
    import os

    seen: dict[str, object] = {}

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        seen["timeline"] = os.environ.get("LAWVM_FI_ENABLE_TIMELINE_INVARIANTS")
        seen["sinks"] = sinks
        return _DummyReplay()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    bench._run_replay_with_bench_warning_capture(
        "2009/953",
        mode="legal_pit",
        diagnostic_replay=True,
        replay_kwargs={"quiet": False},
    )
    assert seen["timeline"] == "1"
    assert os.environ.get("LAWVM_FI_ENABLE_TIMELINE_INVARIANTS") is None
    assert seen["sinks"] is not None
    sinks = cast(Any, seen["sinks"])
    assert sinks.replay_meta_out == {}


def test_quiet_bench_skips_replay_meta_unless_timeline_opt_in(monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_FI_ENABLE_TIMELINE_INVARIANTS", raising=False)
    seen: dict[str, object] = {}

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        seen["sinks"] = sinks
        return _DummyReplay()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    bench._run_replay_with_bench_warning_capture(
        "2000/1",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={"quiet": True},
    )
    assert seen["sinks"] is None


def test_sv_bench_routes_through_typed_expression_lane(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        seen["request"] = request
        return _DummyReplay()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    bench._run_replay_with_bench_warning_capture(
        "1995/1071",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={"quiet": True},
        lang="sv",
    )

    request = cast(Any, seen["request"])
    lane = request.expression_lane
    assert lane is not None
    assert lane.operation_language.value == "fi"
    assert lane.payload_language.value == "sv"
    assert lane.rule_id == "fi.expression_lane.fi_johtolause_payload_body.v1"


def test_official_bench_replay_leaves_oracle_horizon_to_replay(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        seen["request"] = request
        return _DummyReplay()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    bench._run_replay_with_bench_warning_capture(
        "2002/1126",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )

    request = cast(Any, seen["request"])
    assert request.as_of == ""


def test_bench_replay_preserves_explicit_pit_coordinate(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        seen["request"] = request
        return _DummyReplay()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    bench._run_replay_with_bench_warning_capture(
        "2002/1126",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
            "as_of": "2004-01-01",
        },
        lang="sv",
    )

    request = cast(Any, seen["request"])
    assert request.as_of == "2004-01-01"


def test_sv_bench_text_score_reads_sv_oracle(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_ground_truth(sid: str, **kwargs: object) -> str:
        seen["sid"] = sid
        seen.update(kwargs)
        return "svensk text"

    monkeypatch.setattr(bench, "get_ground_truth", fake_ground_truth)
    master = SimpleNamespace(serialize_text=lambda: "svensk text")

    assert bench._lev_sim_fast("1995/1071", master, lang="sv") == 1.0
    assert seen["lang"] == "sv"


def test_sv_bench_oracle_tree_reuses_finland_structural_labels(monkeypatch) -> None:
    root = etree.fromstring(
        b"<body><chapter><num>1 kap.</num><section><num>1 sec</num>"
        b"<content><p>svensk text</p></content></section></chapter></body>"
    )
    monkeypatch.setattr(bench, "get_ground_truth_tree", lambda *args, **kwargs: root)

    projected = bench._bench_oracle_tree("2002/738", lang="sv")
    assert projected is not None
    chapter = projected.find(".//chapter")
    assert chapter is not None
    num = chapter.find("num")
    assert num is not None
    assert num.text == "1 luku"


def test_structural_projection_forwards_explicit_language(monkeypatch) -> None:
    """Every structural bench helper must keep the expression lane explicit."""
    from lawvm.tools import structural_review as sr

    calls: list[dict[str, object]] = []

    def fake_compute(*args: object, **kwargs: object):
        calls.append(dict(kwargs))
        return {}, False

    monkeypatch.setattr(sr, "compute_statute_section_diffs", fake_compute)

    assert bench._structural_sim("2000/1", object(), lang="sv")[0] == 1.0
    assert bench.bench_penalized_section_keys("2000/1", object(), lang="sv") == (
        set(),
        False,
    )
    assert bench._structural_sim_at_selector(
        "2000/1",
        oracle_selector=object(),
        as_of="2026-01-01",
        lang="sv",
    )[0] == 1.0

    assert len(calls) == 3
    assert all(call["lang"] == "sv" for call in calls)


def test_structural_projection_rejects_unknown_language() -> None:
    with pytest.raises(ValueError, match="unsupported Finland bench structural language"):
        bench._structural_sim("2000/1", object(), lang="swe")


def test_saved_run_diagnosis_forwards_language(monkeypatch, capsys) -> None:
    """SV saved-run diagnosis must not fall back to Finnish structural bytes."""
    from lawvm.tools import structural_review as sr

    captured: dict[str, object] = {}
    monkeypatch.setattr(bench, "_load_run_by_label", lambda _label: [("2000/1", 0.5)])
    monkeypatch.setattr(bench, "_bench_tail_proof_summary", lambda _sid: {})

    def fake_compute(*args: object, **kwargs: object):
        captured.update(kwargs)
        return {}, False

    monkeypatch.setattr(sr, "compute_statute_section_diffs", fake_compute)

    bench._diagnose_run("sv-run", 1, None, lang="sv")

    assert captured["lang"] == "sv"
    capsys.readouterr()


def test_show_diagnosis_uses_saved_run_language(monkeypatch) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(bench, "_load_run_language", lambda _label: "sv")

    def fake_diagnose(*args: object, **kwargs: object) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(bench, "_diagnose_run", fake_diagnose)
    bench.main(
        argparse.Namespace(
            show="sv-run",
            diagnose=True,
            top=1,
            filter_decade=None,
            lang="fi",
        )
    )

    assert seen["lang"] == "sv"


def test_fi_bench_oracle_tree_keeps_finnish_tree_identity(monkeypatch) -> None:
    root = etree.fromstring(b"<body><section><num>1 sec</num></section></body>")
    monkeypatch.setattr(bench, "get_ground_truth_tree", lambda *args, **kwargs: root)

    assert bench._bench_oracle_tree("1995/1071", lang="fi") is root


def test_sv_bench_corpus_loader_accepts_curated_and_explicit_shapes(tmp_path) -> None:
    curated = tmp_path / "sv_curated.csv"
    curated.write_text("18,18,2002/738\n")
    explicit = tmp_path / "sv_explicit.csv"
    explicit.write_text("18,2002/738\n")

    assert bench._load_sv_corpus(str(curated)) == [(18, "2002/738")]
    assert bench._load_sv_corpus(str(explicit)) == [(18, "2002/738")]


def test_diagnostic_replay_merges_typed_findings_into_diagnostics(monkeypatch) -> None:
    from lawvm.core.phase_result import Finding, OBSERVATION_ROLE

    class _ReplayWithFinding:
        findings = (
            Finding(
                kind="timeline_invariant_violation",
                role=OBSERVATION_ROLE,
                stage="timeline_invariants",
                blocking=False,
                detail={"code": "timeline_without_ir"},
            ),
        )

        def serialize_text(self) -> str:
            return "foo"

    def fake_call_replay_xml(_replay_xml, *, request, sinks=None):
        return _ReplayWithFinding()

    monkeypatch.setattr(bench, "call_replay_xml", fake_call_replay_xml)
    _master, counts = bench._run_replay_with_bench_warning_capture(
        "2009/953",
        mode="legal_pit",
        diagnostic_replay=True,
        replay_kwargs={"quiet": False},
    )
    assert counts["timeline_robust:timeline_without_ir"] == 1


def test_score_one_can_request_diagnostic_replay(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_replay_xml(sid: str, mode: str = "official_consolidation", **kwargs):
        seen["sid"] = sid
        seen["mode"] = mode
        seen.update(kwargs)
        return _DummyReplay()

    monkeypatch.setattr(bench, "replay_xml", fake_replay_xml)
    monkeypatch.setattr(bench, "_structural_sim", lambda _sid, _master: (1.0, {}))

    sid, sim, status = bench._score_one("2000/1", diagnostic_replay=True)

    assert (sid, sim, status) == ("2000/1", 1.0, "OK")
    assert seen["quiet"] is False
    assert seen["build_full_products"] is True
    assert seen["oracle_selector"] == bench._BENCH_CONSOLIDATED_SELECTOR


def test_is_digit_renesting_mismatch_detects_pure_encoding_difference() -> None:
    """Flat digit-item oracle vs merged LawVM output: pure encoding difference → filtered."""
    sd = {"structural": 4, "label": 0, "text": 3}
    events = [
        {"kind": "facet_removed", "facet_kind": "intro", "unit_kind": "intro",
         "left_text": "Hankkeen edellytyksenä on, että:", "right_text": ""},
        {"kind": "wording_text_changed", "facet_kind": "wording", "unit_kind": "subsection",
         "left_text": "", "right_text": "Hankkeen edellytyksenä on, että:"},
        {"kind": "unit_missing_right", "unit_kind": "item",
         "left_text": "kustannukset ovat kohtuulliset;", "right_text": ""},
        {"kind": "wording_text_changed", "facet_kind": "wording", "unit_kind": "subsection",
         "left_text": "jatko-teksti", "right_text": "1) kustannukset ovat kohtuulliset;"},
        {"kind": "unit_missing_left", "unit_kind": "subsection",
         "left_text": "", "right_text": "jatko-teksti"},
    ]
    assert bench._is_digit_renesting_mismatch(sd, events) is True


def test_is_digit_renesting_mismatch_rejects_content_difference() -> None:
    """When text content differs (not just encoding), do NOT filter."""
    sd = {"structural": 4, "label": 0, "text": 3}
    events = [
        {"kind": "facet_removed", "facet_kind": "intro", "unit_kind": "intro",
         "left_text": "Uusi virasto voi myöntää:", "right_text": ""},
        {"kind": "wording_text_changed", "facet_kind": "wording", "unit_kind": "subsection",
         "left_text": "", "right_text": "Vanha virasto voi myöntää:"},  # DIFFERENT text
        {"kind": "unit_missing_right", "unit_kind": "item",
         "left_text": "kustannukset ovat kohtuulliset;", "right_text": ""},
        {"kind": "unit_missing_left", "unit_kind": "subsection",
         "left_text": "", "right_text": "1) kustannukset ovat kohtuulliset;"},
    ]
    assert bench._is_digit_renesting_mismatch(sd, events) is False


def test_is_digit_renesting_mismatch_rejects_label_changes() -> None:
    """Label changes make the section a real error, not a pure encoding mismatch."""
    sd = {"structural": 2, "label": 1, "text": 0}
    events = [
        {"kind": "facet_removed", "facet_kind": "intro", "unit_kind": "intro",
         "left_text": "Tarkoitetaan:", "right_text": ""},
        {"kind": "unit_missing_right", "unit_kind": "item",
         "left_text": "vesistöllä vesilain mukaista;", "right_text": ""},
        {"kind": "unit_missing_left", "unit_kind": "subsection",
         "left_text": "", "right_text": "1) vesistöllä vesilain mukaista;"},
    ]
    assert bench._is_digit_renesting_mismatch(sd, events) is False


def test_is_digit_renesting_mismatch_rejects_unexpected_event_kinds() -> None:
    """Extra event kinds (e.g. facet_added) prevent filtering."""
    sd = {"structural": 2, "label": 0, "text": 1}
    events = [
        {"kind": "facet_removed", "facet_kind": "intro", "unit_kind": "intro",
         "left_text": "Tarkoitetaan:", "right_text": ""},
        {"kind": "unit_missing_right", "unit_kind": "item",
         "left_text": "vesistöllä;", "right_text": ""},
        {"kind": "unit_missing_left", "unit_kind": "subsection",
         "left_text": "", "right_text": "1) vesistöllä;"},
        {"kind": "facet_added", "facet_kind": "wording", "unit_kind": "wording",
         "left_text": "", "right_text": "extra oracle text"},
    ]
    assert bench._is_digit_renesting_mismatch(sd, events) is False


def test_is_wording_whitespace_only_diff_detects_ocr_word_fusion() -> None:
    """OCR word-fusion: words fused without spaces in replay, corrected in oracle."""
    sd = {"structural": 0, "label": 0, "text": 2}
    events = [
        {"kind": "wording_text_changed",
         "left_text": "kuolemansyynselvittämiseksi ole suoritettava",
         "right_text": "kuolemansyyn selvittämiseksi ole suoritettava"},
        {"kind": "wording_text_changed",
         "left_text": "hoidossakuollut henkilö",
         "right_text": "hoidossa kuollut henkilö"},
    ]
    assert bench._is_wording_whitespace_only_diff(sd, events) is True


def test_is_wording_whitespace_only_diff_rejects_content_change() -> None:
    """Real content difference (not just whitespace) must not be filtered."""
    sd = {"structural": 0, "label": 0, "text": 1}
    events = [
        {"kind": "wording_text_changed",
         "left_text": "terveydenhuollon ammattihenkilöitä",
         "right_text": "sosiaalihuollon ammattihenkilöitä"},  # different word
    ]
    assert bench._is_wording_whitespace_only_diff(sd, events) is False


def test_is_wording_whitespace_only_diff_rejects_structural_diff() -> None:
    """Structural differences prevent the filter from firing."""
    sd = {"structural": 1, "label": 0, "text": 1}
    events = [
        {"kind": "wording_text_changed",
         "left_text": "kuolemansyynselvittämiseksi",
         "right_text": "kuolemansyyn selvittämiseksi"},
    ]
    assert bench._is_wording_whitespace_only_diff(sd, events) is False


def test_is_wording_whitespace_only_diff_rejects_non_wording_event() -> None:
    """Any non-wording_text_changed event prevents the filter."""
    sd = {"structural": 0, "label": 0, "text": 1}
    events = [
        {"kind": "wording_text_changed",
         "left_text": "kuolemansyynselvittämiseksi",
         "right_text": "kuolemansyyn selvittämiseksi"},
        {"kind": "facet_added", "facet_kind": "intro",
         "left_text": "", "right_text": "extra text"},
    ]
    assert bench._is_wording_whitespace_only_diff(sd, events) is False


def test_is_wording_whitespace_only_diff_rejects_quote_char_difference() -> None:
    """Character differences (not just whitespace) like quote marks are NOT filtered."""
    sd = {"structural": 0, "label": 0, "text": 1}
    events = [
        {"kind": "wording_text_changed",
         "left_text": "koordinaatit ovat 60°36,6'P ja 19°13,0'I",
         "right_text": "koordinaatit ovat 60°36,6\"P ja 19°13,0\"I"},  # ' vs "
    ]
    assert bench._is_wording_whitespace_only_diff(sd, events) is False


def test_is_linebreak_hyphenation_only_diff_detects_wrapped_heading() -> None:
    sd = {"structural": 0, "label": 0, "text": 1}
    events = [
        {
            "kind": "heading_text_changed",
            "left_text": "Tjänste- förhållande",
            "right_text": "Tjänsteförhållande",
        }
    ]
    assert bench._is_linebreak_hyphenation_only_diff(sd, events) is True


def test_is_linebreak_hyphenation_only_diff_keeps_real_word_change() -> None:
    sd = {"structural": 0, "label": 0, "text": 1}
    events = [
        {
            "kind": "wording_text_changed",
            "left_text": "EU-lagstiftning",
            "right_text": "nationell lagstiftning",
        }
    ]
    assert bench._is_linebreak_hyphenation_only_diff(sd, events) is False


def test_section_diff_exact_text_relayout_is_comparison_neutral() -> None:
    assert bench._section_diff_is_bench_neutralized(
        {"structural": 2, "label": 0, "exact_text_relayout": True},
        [{"kind": "unit_missing_left", "unit_kind": "subsection"}],
    ) is True


def test_finlex_relayout_key_is_shared_across_fi_sv_and_rejects_word_change() -> None:
    replay = "8 §. Denna lag träder i kraft. Före lagens ikraftträdande."
    oracle = "8 § Denna lag träder i kraft. Före lagens ikraftträdande."
    changed = "8 § Denna lag träder i kraft. Före lagens ikraftträdande skall."

    assert bench._clean_oracle_section_text(replay, lang="sv") == bench._clean_oracle_section_text(
        oracle,
        lang="fi",
    )
    assert bench._clean_oracle_section_text(replay, lang="sv") != bench._clean_oracle_section_text(
        changed,
        lang="sv",
    )


def test_semantic_section_score_neutralizes_canonical_whole_section_relayout(
    monkeypatch,
) -> None:
    replay = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="8",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="8 §."),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="first sentence."),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="second sentence."),),
                    ),
                ),
            ),
        ),
    )
    oracle = etree.fromstring(
        """
        <body>
          <section eId="sec_8">
            <num>8 §</num>
            <subsection><content><p>first sentence. second sentence.</p></content></subsection>
          </section>
        </body>
        """
    )
    monkeypatch.setattr(bench, "_bench_oracle_tree", lambda sid, *, lang: oracle)
    monkeypatch.setattr(bench, "_comparison_ir", lambda master: replay)

    score = bench._semantic_section_score(
        "1974/970",
        SimpleNamespace(serialize_text=lambda: "replay"),
        text_scores=False,
        lang="sv",
        collect_event_rows=True,
    )

    assert score.structural_similarity == 1.0
    assert score.event_rows
    assert all(row.comparison_disposition == "neutralized" for row in score.event_rows)


def test_semantic_section_score_keeps_real_word_change_penalized(monkeypatch) -> None:
    replay = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="8",
                children=(
                    IRNode(kind=IRNodeKind.NUM, text="8 §."),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="first sentence."),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.CONTENT, text="second sentence."),),
                    ),
                ),
            ),
        ),
    )
    oracle = etree.fromstring(
        """
        <body>
          <section eId="sec_8">
            <num>8 §</num>
            <subsection><content><p>first sentence. changed sentence.</p></content></subsection>
          </section>
        </body>
        """
    )
    monkeypatch.setattr(bench, "_bench_oracle_tree", lambda sid, *, lang: oracle)
    monkeypatch.setattr(bench, "_comparison_ir", lambda master: replay)

    score = bench._semantic_section_score(
        "1974/970",
        SimpleNamespace(serialize_text=lambda: "replay"),
        text_scores=False,
        lang="sv",
        collect_event_rows=True,
    )

    assert score.structural_similarity < 1.0
    assert any(row.comparison_disposition == "penalized" for row in score.event_rows)


def test_clean_strips_generic_temporary_residue_without_valiaikaisesti() -> None:
    replay = "3 b §"
    oracle = "3 b § 3 b § oli voimassa 1.10.2021–30.4.2022 L:lla 18.6.2021/540."

    assert bench._clean(replay) == bench._clean(oracle)


def test_summarize_bench_warning_diagnostics_collects_logger_and_python_warnings() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        warnings.warn(
            "ProvisionVersion effective == expires (2013-11-08) — empty same-day temporal interval (source=2014/415)",
            UserWarning,
            stacklevel=2,
        )

    counts = bench._summarize_bench_warning_diagnostics(
        "  [1986/385] COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED: 25/26 units uncovered\n"
        "  WARNING product invariant: example\n",
        "",
        list(caught),
    )

    assert counts["coverage_degraded"] == 1
    assert counts["product_invariant"] == 1
    assert counts["same_day_empty_interval"] == 1


def test_run_benchmark_prints_warning_summary_per_row(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        bench,
        "_score_one_with_warning_summary",
        lambda sid, mode="official_consolidation", *, diagnostic_replay=False, fast=False, text_scores=True, lang="fi": (
            sid,
            0.9,
            "OK",
            0.95,
            {"coverage_degraded": 2, "same_day_empty_interval": 1},
        ),
    )

    results, _lev_sims = bench._run_benchmark([(1, "2000/1")], verbose=True, workers=1)

    assert results[0][:4] == (1, "2000/1", 0.9, "OK")
    out = capsys.readouterr().out
    assert "warnings: temporal: same_day_empty_interval×1 | audit: coverage_degraded×2" in out


def test_benchmark_execution_order_uses_latest_runtime_history(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    run = tmp_path / "20260804_current-head-legal-pit.csv"
    run.write_text(
        "amendments,statute_id,similarity,status,elapsed_s\n"
        "1,short,1.0,OK,2.0\n"
        "1,long,1.0,OK,40.0\n",
        encoding="utf-8",
    )
    run.with_suffix(".evidence.json").write_text(
        '{"filters":{"mode":"legal_pit"},"detail":{"timestamp":"2026-08-04T10:00"}}\n',
        encoding="utf-8",
    )

    ordered = bench._benchmark_execution_order(
        [(100, "short"), (1, "long"), (80, "unseen")], mode="legal_pit"
    )

    assert [sid for _index, (_count, sid) in ordered] == [
        "long",
        "short",
        "unseen",
    ]
    assert [index for index, _item in ordered] == [1, 0, 2]


def test_benchmark_execution_order_ignores_malformed_runtime_rows(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    run = tmp_path / "20260804_current-head-legal-pit.csv"
    run.write_text(
        "amendments,statute_id,similarity,status,elapsed_s\n"
        "1,broken,1.0,OK,not-a-number\n"
        "1,valid,1.0,OK,12.5\n",
        encoding="utf-8",
    )
    run.with_suffix(".evidence.json").write_text(
        '{"filters":{"mode":"legal_pit"},"detail":{"timestamp":"2026-08-04T10:00"}}\n',
        encoding="utf-8",
    )

    ordered = bench._benchmark_execution_order(
        [(99, "broken"), (1, "valid")], mode="legal_pit"
    )

    assert [sid for _index, (_count, sid) in ordered] == ["valid", "broken"]


def test_benchmark_execution_order_is_mode_local_and_prefers_replay_time(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    legal = tmp_path / "20260804_legal.csv"
    legal.write_text(
        "amendments,statute_id,similarity,status,elapsed_s,replay_elapsed_s\n"
        "1,short,1.0,OK,99.0,2.0\n"
        "1,long,1.0,OK,1.0,40.0\n",
        encoding="utf-8",
    )
    legal.with_suffix(".evidence.json").write_text(
        '{"filters":{"mode":"legal_pit"},"detail":{"timestamp":"2026-08-04T10:00"}}\n',
        encoding="utf-8",
    )
    official = tmp_path / "20260805_official.csv"
    official.write_text(
        "amendments,statute_id,similarity,status,elapsed_s,replay_elapsed_s\n"
        "1,long,1.0,OK,1.0,1.0\n",
        encoding="utf-8",
    )
    official.with_suffix(".evidence.json").write_text(
        '{"filters":{"mode":"official_consolidation"},"detail":{"timestamp":"2026-08-05T10:00"}}\n',
        encoding="utf-8",
    )

    ordered = bench._benchmark_execution_order(
        [(1, "short"), (1, "long")], mode="legal_pit"
    )

    assert [sid for _index, (_count, sid) in ordered] == ["long", "short"]


def test_sequential_scheduler_returns_original_result_order(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        bench,
        "_load_runtime_estimates",
        lambda mode: {"short": 1.0, "long": 40.0},
    )

    def fake_score(sid, **kwargs):
        calls.append(sid)
        elapsed_out = kwargs.get("replay_elapsed_out")
        if elapsed_out is not None:
            elapsed_out.append(0.1)
        return sid, 1.0, "OK", 1.0, {}

    monkeypatch.setattr(bench, "_score_one_with_warning_summary", fake_score)
    timings: dict[str, float] = {}
    results, _lev_sims = bench._run_benchmark(
        [(1, "short"), (1, "long")],
        verbose=False,
        workers=1,
        replay_elapsed_out=timings,
    )

    assert calls == ["long", "short"]
    assert [sid for _count, sid, _sim, _status, _elapsed in results] == [
        "short",
        "long",
    ]
    assert timings == {"long": 0.1, "short": 0.1}


def test_heavy_lane_serializes_without_reordering_results(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        bench,
        "_load_runtime_estimates",
        lambda mode: {"first": 9.0, "unseen": 8.5, "second": 12.0},
    )

    def fake_score(sid, **kwargs):
        calls.append(sid)
        elapsed_out = kwargs.get("replay_elapsed_out")
        if elapsed_out is not None:
            elapsed_out.append(0.1)
        return sid, 1.0, "OK", -1.0, {}

    monkeypatch.setattr(bench, "_score_one_with_warning_summary", fake_score)
    timings: dict[str, float] = {}
    results, _lev_sims = bench._run_benchmark(
        [(1, "first"), (1, "unseen"), (1, "second")],
        verbose=False,
        workers=3,
        text_scores=False,
        replay_elapsed_out=timings,
    )

    assert calls == ["second", "first", "unseen"]
    assert [sid for _count, sid, _sim, _status, _elapsed in results] == [
        "first",
        "unseen",
        "second",
    ]
    assert timings == {"second": 0.1, "first": 0.1, "unseen": 0.1}


def test_replay_runtime_budget_is_hard_by_default() -> None:
    results = [
        (1, "slow", 1.0, "OK", 999.0),
        (1, "exact", 1.0, "OK", 999.0),
        (1, "fast", 1.0, "OK", 999.0),
        (1, "no-oracle", -1.0, "NO_TRUTH", 99.0),
    ]

    assert bench._replay_runtime_budget_violations(
        results,
        replay_elapsed={"slow": 10.01, "exact": 10.0, "fast": 9.99},
    ) == [bench.ReplayRuntimeViolation("slow", 10.01, 10.0)]


def test_replay_runtime_budget_rejects_missing_scored_timer() -> None:
    results = [(1, "scored-without-timer", 1.0, "OK", 0.1)]

    assert bench._replay_runtime_budget_violations(
        results,
        replay_elapsed={},
    ) == [bench.ReplayRuntimeViolation("scored-without-timer", float("inf"), 10.0)]


def test_replay_runtime_budget_override_is_exact_and_per_run(capsys) -> None:
    results = [
        (1, "slow", 1.0, "OK", 999.0),
        (1, "other-slow", 1.0, "OK", 999.0),
    ]
    decision = bench._replay_runtime_budget_decision(
        results,
        replay_elapsed={"slow": 10.01, "other-slow": 12.0},
        allowed_slow_statute_ids=("slow",),
    )

    assert decision.gate_status == "failed"
    assert [row.statute_id for row in decision.overridden_violations] == ["slow"]
    assert [row.statute_id for row in decision.blocking_violations] == [
        "other-slow"
    ]
    with pytest.raises(SystemExit) as exc:
        bench._enforce_replay_runtime_budget(
            decision,
            slow_replay_justification="profiled exact statute",
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "other-slow" in err


def test_replay_runtime_budget_exact_override_passes(capsys) -> None:
    results = [(1, "slow", 1.0, "OK", 999.0)]
    decision = bench._replay_runtime_budget_decision(
        results,
        replay_elapsed={"slow": 10.01},
        allowed_slow_statute_ids=("slow",),
    )

    bench._enforce_replay_runtime_budget(
        decision,
        slow_replay_justification="profiled optional attachment path; fix queued",
    )
    assert decision.gate_status == "overridden"
    assert "OVERRIDDEN" in capsys.readouterr().err


def test_replay_runtime_budget_override_cannot_hide_missing_timing() -> None:
    decision = bench._replay_runtime_budget_decision(
        [(1, "missing", 1.0, "OK", 999.0)],
        replay_elapsed={},
        allowed_slow_statute_ids=("missing",),
    )

    assert decision.gate_status == "failed"
    assert decision.overridden_violations == ()
    assert [row.statute_id for row in decision.blocking_violations] == ["missing"]


def test_fi_bench_rejects_empty_slow_replay_statute_id(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        bench.main(argparse.Namespace(allow_slow_replay=[" "]))

    assert exc.value.code == 2
    assert "non-empty exact STATUTE_ID" in capsys.readouterr().err


def test_bench_cli_accepts_repeatable_exact_slow_replay_overrides() -> None:
    args = cli._build_parser().parse_args(
        [
            "bench",
            "--allow-slow-replay",
            "2000/1",
            "--allow-slow-replay",
            "2000/2",
            "--slow-replay-justification",
            "profiled exact rows under controlled load",
        ]
    )

    assert args.allow_slow_replay == ["2000/1", "2000/2"]
    assert (
        args.slow_replay_justification
        == "profiled exact rows under controlled load"
    )


def test_bench_cli_rejects_fi_slow_replay_override_for_other_frontends(
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "lawvm",
            "bench",
            "-j",
            "uk",
            "--allow-slow-replay",
            "2000/1",
            "--slow-replay-justification",
            "profiled exact row",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 2
    assert "only supported with -j fi" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("history", "mode"),
    ((True, "legal_pit"), (False, "all_pit")),
)
def test_fi_bench_rejects_slow_override_when_runtime_gate_is_not_live(
    history,
    mode,
    capsys,
) -> None:
    args = argparse.Namespace(
        allow_slow_replay=["2000/1"],
        slow_replay_justification="profiled exact row",
        history=history,
        mode=mode,
    )

    with pytest.raises(SystemExit) as exc:
        bench.main(args)

    assert exc.value.code == 2
    assert "only for a standard Finland" in capsys.readouterr().err


def test_summarize_bench_replay_result_diagnostics_counts_findings() -> None:
    master = type(
        "ReplayResult",
        (),
        {
            "findings": (
                type("Finding", (), {"kind": "ELAB.SOURCE_PATHOLOGY"})(),
                type("Finding", (), {"kind": "ELAB.SOURCE_PATHOLOGY"})(),
            ),
            "source_adjudication": type("SourceAdjudication", (), {"oracle_suspect": "stale_oracle"})(),
        },
    )()

    counts = bench._summarize_bench_replay_result_diagnostics(master, Counter({"coverage_degraded": 1}))

    assert counts["coverage_degraded"] == 1
    assert counts["finding:ELAB.SOURCE_PATHOLOGY"] == 2
    assert counts["source_adjudication:oracle_suspect"] == 1
    summary = bench._format_bench_warning_summary(counts)
    assert summary.startswith("  diagnostics: ")
    assert "operative: ELAB.SOURCE_PATHOLOGY×2" in summary
    assert "oracle: oracle_suspect×1" in summary


def test_format_tiered_bench_warning_summary_collapses_registry_stage() -> None:
    counts = Counter(
        {
            "finding:ELAB.REGISTRY_STAGE": 120,
            "finding:ELAB.REGISTRY_PIPELINE": 30,
            "timeline_robust:content_mismatch": 2,
            "coverage_degraded": 1,
        }
    )
    summary = bench_diagnostic_tiers.format_tiered_bench_warning_summary(counts)
    assert "timeline_robust: content_mismatch×2" in summary
    assert "audit: registry_stage×150, coverage_degraded×1" in summary


def test_save_bench_diagnostic_sidecar_writes_structured_rows(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    run_path = tmp_path / "20260619T1200_demo.csv"
    run_path.write_text("amendments,statute_id,similarity,status,elapsed_s\n", encoding="utf-8")

    sidecar_path = bench._save_bench_diagnostic_sidecar(
        run_path=run_path,
        label="demo",
        results=[(1, "2000/1", 0.9, "OK", 1.0)],
        diagnostic_counts={
            "2000/1": {
                "timeline_robust:content_mismatch": 1,
                "finding:ELAB.REGISTRY_STAGE": 18,
            }
        },
    )

    assert sidecar_path is not None
    text = sidecar_path.read_text(encoding="utf-8")
    assert text.count('"schema": "fi_bench_diagnostic.v1"') == 2
    assert '"diagnostic_tier": "timeline_robust"' in text
    assert '"diagnostic_key": "timeline_robust:content_mismatch"' in text
    assert '"diagnostic_tier": "audit"' in text


def test_save_bench_semantic_events_sidecar_preserves_typed_event_identity(
    tmp_path,
) -> None:
    run_path = tmp_path / "20260810T1200_demo.csv"
    row = BenchSemanticDiffEventRow(
        work_id="2000/1",
        language="sv",
        state_coordinate="2026-08-10",
        section_key="chapter:2/section:7",
        event_id="e" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="wording_text_changed",
        semantic_path=("section:7", "subsection:1", "item:__ord_1"),
        match_basis="canonical_label",
        unit_kind="item",
        unit_label="1",
        facet_kind="wording",
        left_text="FI text",
        right_text="SV text",
        left_badge="1 kohta",
        right_badge="1 kohta",
        oracle_diagnosis="",
        comparison_disposition="penalized",
        attribution_witness_refs=(
            "fi.sv.segmentation_displacement.v1:event-left->event-right",
        ),
    )

    path, row_count = bench._save_bench_semantic_events_sidecar(
        run_path=run_path,
        event_rows={"2000/1": (row,)},
    )

    assert path is not None
    assert row_count == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == "lawvm.semantic_bench_event.v2"
    assert payload["event_id"] == "e" * 64
    assert payload["attribution_witness_refs"] == [
        "fi.sv.segmentation_displacement.v1:event-left->event-right"
    ]
    assert payload["semantic_path"][-1] == "item"
    assert "__ord_1" not in path.read_text(encoding="utf-8")


def test_fi_sv_semantic_event_tally_is_derived_from_typed_rows() -> None:
    row = BenchSemanticDiffEventRow(
        work_id="2000/1",
        language="sv",
        state_coordinate="2026-08-10",
        section_key="section:7",
        event_id="e" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="unit_missing_left",
        semantic_path=("section:7",),
        match_basis="sequence_alignment",
        unit_kind="subsection",
        unit_label="1",
        facet_kind="",
        left_text="",
        right_text="sv body",
        left_badge="",
        right_badge="1 §",
        oracle_diagnosis="",
        comparison_disposition="neutralized",
        attribution_causes=("SV_SEGMENTATION_ONLY",),
        event_multiplicity=2,
    )

    tally = bench._fi_sv_semantic_event_tally(
        language="sv",
        event_rows={"2000/1": (row,)},
    )

    assert tally is not None
    assert tally["schema"] == "fi_sv.external_diff_tally.v1"
    assert tally["weighted_event_count"] == 2
    assert tally["event_kinds"][0]["key"] == "unit_missing_left"
    assert tally["event_kinds"][0]["count"] == 2
    assert tally["consult_categories"][0]["key"] == "one_sided_unit_or_address"
    assert tally["consult_categories"][0]["count"] == 2

    assert bench._fi_sv_semantic_event_tally(language="fi", event_rows={}) is None


def test_merge_sv_attribution_diagnostics_counts_candidate_rules() -> None:
    score = bench._BenchSemanticScore(
        structural_similarity=0.5,
        adjusted_levenshtein_similarity=0.9,
        event_counts=Counter(),
        sv_attribution_candidate_rule_counts=Counter(
            {"fi.sv.oracle_suspect_candidate.v1": 3}
        ),
    )

    merged = bench._merge_sv_attribution_diagnostics(
        Counter({"existing": 1}), score
    )

    assert merged["existing"] == 1
    assert merged["sv_attribution_candidate_rule:fi.sv.oracle_suspect_candidate.v1"] == 3


def test_sv_duplicate_projection_requires_every_section_event() -> None:
    duplicate_rule = "fi.sv.base_source_oracle_duplicate_projection.v1"
    duplicate_event = {"kind": "unit_missing_left"}
    unrelated_event = {"kind": "wording_text_changed"}
    duplicate_ids = {id(duplicate_event): (duplicate_rule,)}

    assert bench._sv_oracle_duplicate_projection_rule_ids(
        language="sv",
        section_diff={"structural": 1},
        events=[duplicate_event],
        event_rule_ids=duplicate_ids,
    ) == (duplicate_rule,)
    assert bench._sv_oracle_duplicate_projection_rule_ids(
        language="sv",
        section_diff={"structural": 1},
        events=[duplicate_event, unrelated_event],
        event_rule_ids=duplicate_ids,
    ) == ()
    assert bench._sv_oracle_duplicate_projection_rule_ids(
        language="sv",
        section_diff={"structural": 1, "text": 1},
        events=[duplicate_event],
        event_rule_ids=duplicate_ids,
    ) == ()


def test_save_bench_semantic_events_sidecar_exports_candidate_witnesses(tmp_path) -> None:
    row = BenchSemanticDiffEventRow(
        work_id="2009/1182",
        language="sv",
        state_coordinate="2011-07-01",
        section_key="section:1",
        event_id="e" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="wording_text_changed",
        semantic_path=("section:1", "subsection:1"),
        match_basis="exact_label",
        unit_kind="subsection",
        unit_label="1",
        facet_kind="wording",
        left_text="old",
        right_text="new",
        left_badge="1 mom.",
        right_badge="1 mom.",
        oracle_diagnosis="",
        comparison_disposition="penalized",
        candidate_rule_ids=("fi.sv.oracle_suspect_candidate.v1",),
        candidate_witness_refs=(
            "effect:effect-1",
            "oracle_checkpoint:fi.oracle_checkpoint.proof.v1:test",
        ),
    )

    path, row_count = bench._save_bench_semantic_events_sidecar(
        run_path=tmp_path / "candidate.csv",
        event_rows={"2009/1182": (row,)},
    )

    assert path is not None
    assert row_count == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["candidate_rule_ids"] == ["fi.sv.oracle_suspect_candidate.v1"]
    assert payload["candidate_witness_refs"] == [
        "effect:effect-1",
        "oracle_checkpoint:fi.oracle_checkpoint.proof.v1:test",
    ]


def test_save_bench_semantic_events_sidecar_preserves_duplicate_identity(tmp_path) -> None:
    row = BenchSemanticDiffEventRow(
        work_id="2000/1",
        language="fi",
        state_coordinate="bench",
        section_key="section:1",
        event_id="d" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="wording_text_changed",
        semantic_path=("section:1",),
        match_basis="exact_label",
        unit_kind="section",
        unit_label="1",
        facet_kind="wording",
        left_text="left",
        right_text="right",
        left_badge="1 §",
        right_badge="1 §",
        oracle_diagnosis="",
        comparison_disposition="penalized",
    )

    path, row_count = bench._save_bench_semantic_events_sidecar(
        run_path=tmp_path / "duplicate.csv",
        event_rows={"2000/1": (row, row)},
    )

    assert path is not None
    assert row_count == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["event_id"] == "d" * 64
    assert payload["event_multiplicity"] == 2


def test_save_bench_semantic_events_sidecar_marks_distinct_identity_collision(tmp_path) -> None:
    def _row(right_text: str) -> BenchSemanticDiffEventRow:
        return BenchSemanticDiffEventRow(
            work_id="2000/1",
            language="fi",
            state_coordinate="bench",
            section_key="section:1",
            event_id="c" * 64,
            left_root_digest="a" * 64,
            right_root_digest="b" * 64,
            kind="wording_text_changed",
            semantic_path=("section:1",),
            match_basis="exact_label",
            unit_kind="section",
            unit_label="1",
            facet_kind="wording",
            left_text="left",
            right_text=right_text,
            left_badge="1 §",
            right_badge="1 §",
            oracle_diagnosis="",
            comparison_disposition="penalized",
        )

    first = _row("right-a")
    second = _row("right-b")

    path, row_count = bench._save_bench_semantic_events_sidecar(
        run_path=tmp_path / "collision.csv",
        event_rows={"2000/1": (first, second)},
    )

    assert path is not None
    assert row_count == 2
    payloads = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(payloads) == 2
    assert {row["producer_event_id"] for row in payloads} == {"c" * 64}
    assert all(row["identity_collision"] for row in payloads)
    assert len({row["event_id"] for row in payloads}) == 2


def test_save_bench_terminal_coverage_sidecar_preserves_typed_partition(tmp_path) -> None:
    from lawvm.finland.effect_terminal_account import (
        FiSvEffectTerminalCoverage,
        FiSvEffectTerminalStatus,
    )

    coverage = FiSvEffectTerminalCoverage(
        expected_occurrence_count=1,
        terminal_row_count=1,
        source_occurrence_count=1,
        rejected_occurrence_count=0,
        orphan_audit_count=0,
        rejected_terminal_count=0,
        orphan_terminal_count=0,
        closed_status_count=1,
        duplicate_source_keys=(),
        duplicate_terminal_keys=(),
        missing_source_keys=(),
        complete=True,
        status_counts=((FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE, 1),),
    )

    path, row_count = bench._save_bench_terminal_coverage_sidecar(
        run_path=tmp_path / "sv-run.csv",
        coverage_by_statute={"1971/525": coverage},
    )

    assert path is not None
    assert path == tmp_path / "sv-run.terminal-coverage.jsonl"
    assert row_count == 1
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kind"] == "APPLY.SV_EFFECT_TERMINAL_COVERAGE"
    assert payload["source_statute"] == "1971/525"
    assert payload["detail"]["complete"] is True
    assert payload["detail"]["status_counts"] == {
        "APPLIED_PAYLOAD_FREE": 1,
    }
    assert payload["detail"]["duplicate_audit_count"] == 0


def test_fi_sv_terminal_stratum_tally_rolls_up_typed_cells() -> None:
    from lawvm.finland.effect_terminal_account import (
        FiSvEffectTerminalCoverage,
        FiSvEffectTerminalStatus,
        FiSvEffectTerminalStratum,
    )

    coverage = FiSvEffectTerminalCoverage(
        expected_occurrence_count=2,
        terminal_row_count=2,
        source_occurrence_count=2,
        rejected_occurrence_count=0,
        orphan_audit_count=0,
        rejected_terminal_count=0,
        orphan_terminal_count=0,
        closed_status_count=2,
        duplicate_source_keys=(),
        duplicate_terminal_keys=(),
        missing_source_keys=(),
        complete=True,
        status_counts=(
            (FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE, 1),
            (FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD, 1),
        ),
        stratum_counts=(
            FiSvEffectTerminalStratum(
                action_family="repeal",
                target_granularity="section",
                source_decade="2020s",
                payload_mode="payload_free",
                status=FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE,
                count=1,
            ),
            FiSvEffectTerminalStratum(
                action_family="replace",
                target_granularity="section",
                source_decade="2020s",
                payload_mode="exact_sv_payload",
                status=FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD,
                count=1,
            ),
        ),
    )

    tally = bench._fi_sv_terminal_stratum_tally(
        language="sv",
        coverage_by_statute={"2020/1": coverage},
    )

    assert tally is not None
    assert tally["coverage_row_count"] == 1
    assert tally["complete_row_count"] == 1
    assert tally["terminal_row_count"] == 2
    assert tally["stratum_count"] == 2
    assert [row["action_family"] for row in tally["strata"]] == [
        "repeal",
        "replace",
    ]


def test_oracle_check_diagnostics_are_oracle_tier() -> None:
    from lawvm.tools import bench_diagnostic_tiers

    key = "oracle_check:top_diagnosis:ORACLE_STALE"

    assert bench_diagnostic_tiers.classify_bench_diagnostic_key(key) == "oracle"
    summary = bench_diagnostic_tiers.format_tiered_bench_warning_summary(Counter({key: 1}))
    assert "oracle: oracle_check:ORACLE_STALE×1" in summary


def test_oracle_stale_adjusted_stats_enriches_diagnostic_counts(monkeypatch) -> None:
    monkeypatch.setattr(
        bench,
        "_run_oracle_checks_parallel",
        lambda sids, workers, mode="official_consolidation", progress=False: {
            "2000/1": {"top_diagnosis": "ORACLE_STALE"},
            "2000/2": {"top_diagnosis": "REPLAY_EXTRA"},
            "2000/3": {"top_diagnosis": "UNKNOWN"},
        },
    )
    diagnostic_counts: dict[str, dict[str, int]] = {}

    summary = bench._oracle_stale_adjusted_stats(
        [
            (1, "2000/1", 0.8, "OK", 0.1),
            (1, "2000/2", 0.7, "OK", 0.1),
            (1, "2000/3", 0.6, "OK", 0.1),
        ],
        workers=1,
        diagnostic_counts=diagnostic_counts,
    )

    assert summary is not None
    assert summary["excluded"] == ["2000/1"]
    assert diagnostic_counts["2000/1"]["oracle_check:top_diagnosis:ORACLE_STALE"] == 1
    assert diagnostic_counts["2000/2"]["oracle_check:top_diagnosis:REPLAY_EXTRA"] == 1
    assert "2000/3" not in diagnostic_counts


def test_print_bench_diagnostic_tier_rollup(capsys: pytest.CaptureFixture[str]) -> None:
    from lawvm.tools import bench_diagnostic_tiers

    bench_diagnostic_tiers.print_bench_diagnostic_tier_rollup(
        Counter(
            {
                "timeline_robust:content_mismatch": 2,
                "finding:ELAB.REGISTRY_STAGE": 40,
            }
        )
    )
    out = capsys.readouterr().out
    assert "Diagnostic tier rollup:" in out
    assert "timeline_robust: content_mismatch×2" in out
    assert "audit: registry_stage×40" in out


def test_enrich_bench_finding_counts_splits_timeline_by_tier() -> None:
    from lawvm.core.phase_result import Finding, OBSERVATION_ROLE

    master = type(
        "ReplayResult",
        (),
        {
            "findings": (
                Finding(
                    kind="timeline_invariant_violation",
                    role=OBSERVATION_ROLE,
                    stage="timeline_invariants",
                    blocking=False,
                    detail={"code": "overlapping_permanent", "tier": "robust"},
                ),
                Finding(
                    kind="timeline_invariant_violation",
                    role=OBSERVATION_ROLE,
                    stage="timeline_invariants",
                    blocking=False,
                    detail={"code": "duplicate_permanent_version_row", "tier": "materialization_variant"},
                ),
            ),
            "source_adjudication": None,
        },
    )()

    counts = bench_diagnostic_tiers.enrich_bench_finding_counts(master)
    assert counts["timeline_robust:overlapping_permanent"] == 1
    assert counts["timeline_variant:duplicate_permanent_version_row"] == 1


def test_enrich_bench_finding_counts_surfaces_sv_terminal_coverage() -> None:
    from lawvm.finland.effect_terminal_account import FiSvEffectTerminalCoverage

    coverage = FiSvEffectTerminalCoverage(
        expected_occurrence_count=2,
        terminal_row_count=1,
        source_occurrence_count=2,
        rejected_occurrence_count=0,
        orphan_audit_count=1,
        duplicate_audit_count=1,
        rejected_terminal_count=0,
        orphan_terminal_count=1,
        closed_status_count=1,
        duplicate_source_keys=(),
        duplicate_terminal_keys=(),
        missing_source_keys=(),
        complete=False,
    )
    master = SimpleNamespace(
        findings=(),
        source_adjudication=SimpleNamespace(
            oracle_suspect="",
            commensurability=SimpleNamespace(language="sv"),
        ),
        products=SimpleNamespace(fi_sv_effect_terminal_coverage=coverage),
    )

    counts = bench_diagnostic_tiers.enrich_bench_finding_counts(master)

    assert counts["fi_sv_terminal_coverage:incomplete"] == 1
    assert counts["fi_sv_terminal_coverage_gap:orphan_audit_count"] == 1
    assert counts["fi_sv_terminal_coverage_gap:duplicate_audit_count"] == 1
    assert counts["fi_sv_terminal_coverage_gap:orphan_terminal_count"] == 1


def test_merge_bench_structural_diagnostics_counts_event_families() -> None:
    counts = bench._merge_bench_structural_diagnostics(
        Counter({"coverage_degraded": 1}),
        {"missing_section": 2, "extra_section": 0},
    )

    assert counts["coverage_degraded"] == 1
    assert counts["structural:missing_section"] == 2
    assert counts["structural:extra_section"] == 0


def test_score_one_with_warning_summary_preserves_structural_event_counts(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (_DummyReplay(), Counter({"coverage_degraded": 1})),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda sid, master, *, text_scores, lang="fi": bench._BenchSemanticScore(
            structural_similarity=0.9,
            adjusted_levenshtein_similarity=0.95,
            event_counts=Counter({"missing_section": 2}),
        ),
    )

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary("2000/1")

    assert (sid, sim, status, lev_sim) == ("2000/1", 0.9, "OK", 0.95)
    assert counts["coverage_degraded"] == 1
    assert counts["structural:missing_section"] == 2


def test_semantic_section_score_does_not_score_replay_against_only_repeal_shell(
    monkeypatch,
) -> None:
    replay = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="live wording"),),
            ),
        ),
    )
    oracle = etree.fromstring(
        """
        <body>
          <section eId="sec_5v20250061">
            <num>5 §</num>
            <subsection>
              <content><p>5 § har upphävts genom L 28.2.2025/61.</p></content>
            </subsection>
          </section>
        </body>
        """
    )
    monkeypatch.setattr(bench, "_bench_oracle_tree", lambda sid, *, lang: oracle)
    monkeypatch.setattr(bench, "_comparison_ir", lambda master: replay)
    monkeypatch.setattr(bench, "get_ground_truth", lambda *args, **kwargs: "oracle")

    score = bench._semantic_section_score(
        "1961/302",
        SimpleNamespace(serialize_text=lambda: "replay"),
        text_scores=True,
        lang="sv",
    )

    assert score.comparison_status == "NO_ORACLE_SECS"
    assert score.structural_similarity == -1.0


def test_semantic_section_score_can_export_typed_producer_events(monkeypatch) -> None:
    replay = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="5",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="FI wording"),),
            ),
        ),
    )
    oracle = etree.fromstring(
        """
        <body>
          <section eId="sec_5v20250061">
            <num>5 §</num>
            <subsection><content><p>SV wording</p></content></subsection>
          </section>
        </body>
        """
    )
    monkeypatch.setattr(bench, "_bench_oracle_tree", lambda sid, *, lang: oracle)
    monkeypatch.setattr(bench, "_comparison_ir", lambda master: replay)

    score = bench._semantic_section_score(
        "2000/1",
        SimpleNamespace(serialize_text=lambda: "replay"),
        text_scores=False,
        collect_event_rows=True,
    )

    assert score.event_rows
    assert all(len(row.event_id) == 64 for row in score.event_rows)
    assert all("__" not in token for row in score.event_rows for token in row.semantic_path)
    assert all(row.comparison_disposition in {"penalized", "neutralized"} for row in score.event_rows)


def test_sv_base_payload_omission_candidate_rejects_ambiguous_text() -> None:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="19",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="same base wording"),),
            ),
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="same base wording"),),
            ),
        ),
    )
    candidate = bench._sv_base_source_oracle_omission_candidate(
        sid="1988/460",
        master=SimpleNamespace(
            base_expression_source_pair=SimpleNamespace(payload_bytes=b"payload")
        ),
        event={
            "kind": "unit_missing_right",
            "semantic_path": ["section:19", "subsection:3"],
            "left_text": "same base wording",
        },
        source_effects=(),
        commensurability=SimpleNamespace(
            status=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            observed_manifestation_id="oracle",
            keeper_date_consolidated="2015-12-17",
            checkpoint_proof=SimpleNamespace(proof_id="checkpoint"),
        ),
        source_sections={"section:19": section},
    )

    assert candidate is None


def test_sv_base_payload_omission_candidate_accepts_exact_relocation_witness() -> None:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="19",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="2",
                children=(IRNode(kind=IRNodeKind.CONTENT, text="old base wording"),),
            ),
        ),
    )
    instrument = SourceInstrumentRef(instrument_id="1995/344", effective="1995-02-10")
    relocation = EffectRef(
        effect_id="effect-renumber-19-2-to-19-3",
        source_instrument=instrument,
        target_statute="1988/460",
        target_address=LegalAddress(path=(("section", "19"), ("subsection", "2"))),
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="renumber-19-2",
            rule_id="fi.legal_operation.effect_declaration",
        ),
    )
    candidate = bench._sv_base_source_oracle_omission_candidate(
        sid="1988/460",
        master=SimpleNamespace(
            base_expression_source_pair=SimpleNamespace(payload_bytes=b"payload")
        ),
        event={
            "kind": "unit_missing_right",
            "semantic_path": ["section:19", "subsection:3"],
            "left_text": "old base wording",
        },
        source_effects=(relocation,),
        commensurability=SimpleNamespace(
            status=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            observed_manifestation_id="oracle",
            keeper_date_consolidated="2015-12-17",
            checkpoint_proof=SimpleNamespace(proof_id="checkpoint"),
        ),
        source_sections={"section:19": section},
        operation_action_type="renumber",
    )

    assert candidate is not None
    assert candidate.source_unit_path == "section:19/subsection:2"
    assert candidate.replay_unit_path == "section:19/subsection:3"
    assert candidate.replay_authorized is False


def test_sv_base_oracle_duplicate_candidate_matches_composite_subtree_only_once() -> None:
    """Composite oracle units are matched by typed subtree, never by position."""

    def source_subsection(label: str, intro: str, wording: str) -> IRNode:
        return IRNode(
            kind=IRNodeKind.SUBSECTION,
            label=label,
            children=(
                IRNode(kind=IRNodeKind.INTRO, text=intro),
                IRNode(
                    kind=IRNodeKind.ITEM,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.CONTENT, text=wording),),
                ),
            ),
        )

    def oracle_subsection(
        label: str, intro: str, wording: str
    ) -> SemanticStructureNode:
        return SemanticStructureNode(
            kind="subsection",
            label=label,
            facets=(SemanticStructureFacet(kind="intro", text=intro),),
            children=(
                SemanticStructureNode(
                    kind="item",
                    label="1",
                    text=wording,
                    facets=(SemanticStructureFacet(kind="wording", text=wording),),
                ),
            ),
        )

    source = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            source_subsection("1", "first intro", "first wording"),
            source_subsection("2", "duplicate intro", "duplicate wording"),
        ),
    )
    oracle = SemanticStructureNode(
        kind="section",
        label="12",
        children=(
            oracle_subsection("1", "first intro", "first wording"),
            oracle_subsection("2", "duplicate intro", "duplicate wording"),
            oracle_subsection("3", "duplicate intro", "duplicate wording"),
        ),
    )
    checkpoint = SimpleNamespace(
        status=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
        observed_manifestation_id="oracle",
        keeper_date_consolidated="2020-01-01",
        checkpoint_proof=SimpleNamespace(proof_id="checkpoint"),
    )
    master = SimpleNamespace(
        base_expression_source_pair=SimpleNamespace(payload_bytes=b"payload")
    )
    event = {
        "kind": "unit_missing_left",
        "semantic_path": ["section:12", "subsection:3"],
    }

    candidate = bench._sv_base_source_oracle_duplicate_candidate(
        sid="synthetic/1",
        master=master,
        event=event,
        source_effects=(),
        commensurability=checkpoint,
        source_sections={"section:12": source},
        oracle_semantic=oracle,
    )
    assert candidate is not None
    assert candidate.source_unit_path == "section:12/subsection:2"
    assert candidate.oracle_unit_path == "section:12/subsection:3"
    assert candidate.source_text_digest == candidate.oracle_text_digest

    # A second identical base subtree is ambiguous; no positional tie-breaker
    # may promote either source unit into an oracle claim.
    ambiguous_source = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        children=(
            source_subsection("1", "first intro", "first wording"),
            source_subsection("2", "duplicate intro", "duplicate wording"),
            source_subsection("4", "duplicate intro", "duplicate wording"),
        ),
    )
    assert (
        bench._sv_base_source_oracle_duplicate_candidate(
            sid="synthetic/1",
            master=master,
            event=event,
            source_effects=(),
            commensurability=checkpoint,
            source_sections={"section:12": ambiguous_source},
            oracle_semantic=oracle,
        )
        is None
    )


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="Finlex corpus is not available",
)
def test_real_sv_base_source_wording_with_keeper_skew_is_not_replay_authority() -> None:
    """1993/1289 keeps keeper-skew evidence ahead of a source candidate.

    The selected 1994-06-28 consolidation changes four tiny base-expression
    units.  Its typed checkpoint has an unresolved effective-date
    qualification, so keeper skew owns the comparison row and suppresses the
    weaker base-source/oracle candidate.  The remaining source-typo candidate
    is still evidence-only and never authorizes replay.
    """

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1993/1289",
        mode="legal_pit",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1993/1289",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    candidates = [
        row
        for row in score.event_rows
        if row.candidate_rule_ids
        and "fi.sv.base_source_oracle_candidate.v1" in row.candidate_rule_ids
    ]
    assert candidates == []
    affected = {
        (row.section_key, row.semantic_path[-1]): row
        for row in score.event_rows
        if (row.section_key, row.semantic_path[-1]) in {
            ("section:6", "heading"),
            ("section:6", "subsection:2"),
            ("section:8", "subsection:1"),
            ("section:12", "subsection:1"),
        }
    }
    assert set(affected) == {
        ("section:6", "heading"),
        ("section:6", "subsection:2"),
        ("section:8", "subsection:1"),
        ("section:12", "subsection:1"),
    }
    assert all(
        row.attribution_causes == ("SV_KEEPER_CORRECTION",)
        and row.comparison_disposition == "penalized"
        and "fi.sv.base_source_oracle_candidate.v1" not in row.candidate_rule_ids
        and all("base_source:" not in ref for ref in row.candidate_witness_refs)
        for row in affected.values()
    )


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_base_source_candidate_with_keeper_skew_is_not_promoted() -> None:
    """1997/199 keeps keeper-skew evidence ahead of source candidates.

    The selected checkpoint has an unresolved effective-date qualification.
    Its keeper correction therefore owns the wording rows and suppresses the
    weaker base-source/oracle candidate, including around lifecycle effects.
    Any remaining source-typo candidate remains comparison evidence only.
    """

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1997/199",
        mode="legal_pit",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1997/199",
        master,
        text_scores=False,
        lang="sv",
        collect_event_rows=True,
    )
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    affected = {
        row.semantic_path: row
        for row in score.event_rows
        if row.semantic_path in {
            ("section:3", "subsection:1"),
            ("section:3", "subsection:2"),
            ("section:12", "subsection:1", "item:4"),
            ("section:12", "subsection:1", "item:5"),
        }
    }
    assert set(affected) == {
        ("section:3", "subsection:1"),
        ("section:3", "subsection:2"),
        ("section:12", "subsection:1", "item:4"),
        ("section:12", "subsection:1", "item:5"),
    }
    assert all(
        row.comparison_disposition == "penalized"
        and row.attribution_causes == ("SV_KEEPER_CORRECTION",)
        and "fi.sv.base_source_oracle_candidate.v1" not in row.candidate_rule_ids
        and all("base_source:" not in ref for ref in row.candidate_witness_refs)
        for row in affected.values()
    )


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_oracle_base_duplicate_is_keeper_skew_evidence_only() -> None:
    """2007/1477 keeps an oracle-only duplicate under keeper-skew evidence."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2007/1477",
        mode="legal_pit",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "2007/1477",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "section:1"
        and row.semantic_path[-1] == "subsection:3"
    ]
    assert len(rows) == 1
    row = rows[0]
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert row.comparison_disposition == "penalized"
    assert row.attribution_causes == ("SV_KEEPER_CORRECTION",)
    assert row.candidate_rule_ids == ()
    assert row.candidate_witness_refs == ()
    assert row.attribution_witness_refs == ()
    assert score.structural_similarity < 1.0
    assert score.adjusted_levenshtein_similarity < 1.0


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_oracle_composite_duplicate_is_keeper_skew_evidence_only() -> None:
    """2010/756 keeps a composite duplicate below keeper-skew authority."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2010/756",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "2010/756",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "section:12"
        and row.semantic_path == ("section:12", "subsection:3")
    ]
    assert len(rows) == 1
    row = rows[0]
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert row.comparison_disposition == "neutralized"
    assert row.left_text == row.right_text == ""
    assert row.attribution_causes == ("SV_KEEPER_CORRECTION",)
    assert row.candidate_rule_ids == ()
    assert row.candidate_witness_refs == ()
    assert row.attribution_witness_refs == ()


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_base_payload_duplicate_is_evidence_only() -> None:
    """2006/576 records an untouched raw-SV base duplicate at a second oracle path."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2006/576",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "2006/576",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "chapter:2/section:21"
        and row.semantic_path == ("section:21", "subsection:2")
        and row.candidate_rule_ids
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row.candidate_rule_ids == (
        "fi.sv.base_source_oracle_duplicate_candidate.v1",
    )
    assert row.candidate_witness_refs
    assert row.attribution_causes == ("SV_ORACLE_SUSPECT",)


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_base_payload_omission_respects_noncommensurate_checkpoint() -> None:
    """1988/460 keeps a Swedish base unit at a newer replay checkpoint.

    The selected consolidation predates a 2015/1583 effect, so this row is
    deliberately outside the exact comparison denominator.  The omission
    witness must remain visible as ``SV_ORACLE_NEWER`` rather than being
    promoted to an oracle-suspect candidate without an exact checkpoint.
    """

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1988/460",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1988/460",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "section:19"
        and row.semantic_path == ("section:19", "subsection:3")
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row.attribution_causes == ("SV_ORACLE_NEWER",)
    assert row.candidate_rule_ids == ()
    assert row.candidate_witness_refs == ()


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_base_omission_without_typed_relocation_stays_payload_shape() -> None:
    """1992/1256 preserves omission shape evidence under keeper skew."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1992/1256",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1992/1256",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "chapter:2/section:3"
        and row.semantic_path == ("section:3", "subsection:2")
    ]
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.comparison_disposition == "penalized"
    assert row.attribution_causes == ("SV_KEEPER_CORRECTION",)
    assert row.candidate_rule_ids == ()
    assert row.candidate_witness_refs == ()
    shape_rows = [
        event
        for event in score.event_rows
        if event.section_key == "chapter:6/section:63"
        and event.semantic_path == ("section:63", "subsection:3")
        and event.kind == "wording_text_changed"
    ]
    assert len(shape_rows) == 1
    assert shape_rows[0].kind == "wording_text_changed"
    assert shape_rows[0].left_text == ""
    assert shape_rows[0].comparison_disposition == "neutralized"
    assert shape_rows[0].attribution_causes == (
        "SV_KEEPER_CORRECTION",
    )
    assert shape_rows[0].candidate_rule_ids == ()
    assert shape_rows[0].candidate_witness_refs == ()
    assert "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE" in (
        shape_rows[0].source_pathology_codes
    )


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_entry_into_force_parenthetical_is_typed_presentation_residual() -> None:
    """1995/370's Swedish consolidation carries a publication-only date note."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1995/370",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1995/370",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    rows = [
        row
        for row in score.event_rows
        if row.section_key == "chapter:6/section:24"
        and row.semantic_path == ("section:24", "subsection:2")
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row.comparison_disposition == "neutralized"
    commensurability = master.source_adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert commensurability.checkpoint_proof is not None
    assert commensurability.checkpoint_proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert row.attribution_causes == ("SV_KEEPER_CORRECTION",)
    assert "SV_ORACLE_PRESENTATION" not in row.attribution_causes
    assert row.candidate_rule_ids == ()
    assert row.candidate_witness_refs == ()
    assert row.oracle_presentation_rule_ids == (
        "fi.finlex.oracle_amendment_entry_into_force_parenthetical.v1",
    )
    assert row.attribution_witness_refs == (
        "oracle_presentation:fi.finlex.oracle_amendment_entry_into_force_parenthetical.v1",
    )


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_payload_free_repeal_uses_typed_effect_witness() -> None:
    """2007/508 exports the chapter-qualified 2011/40 transition exactly."""

    from lawvm.tools.section_keys import extract_ir_sections

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2007/508",
        mode="legal_pit",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "2007/508",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    replay_sections = extract_ir_sections(bench._comparison_ir(master))
    assert all(
        f"chapter:7/section:{number}" in replay_sections
        for number in range(28, 50)
    )
    assert not any(
        f"section:{number}" in replay_sections for number in range(34, 50)
    )
    rows = [
        row
        for row in score.event_rows
        if row.comparison_disposition == "editorial"
        and row.section_key == "chapter:7/section:48"
        and row.semantic_path[-1] == "subsection:2"
    ]
    assert len(rows) == 1
    assert rows[0].kind == "editorial_repeal_notice"
    assert rows[0].attribution_causes == ("SV_TOMBSTONE_PRESENTATION",)
    assert not any(
        row.section_key == "chapter:7/section:48"
        and row.semantic_path[-1] == "subsection:1"
        for row in score.event_rows
    )
    assert not any(
        row.section_key == "chapter:7/section:35"
        and row.semantic_path[-1] == "item:12"
        for row in score.event_rows
    )
    repeal_effects = tuple(
        effect
        for effect in master.products.source_effects
        if effect.source_instrument.instrument_id == "2011/40"
        and effect.target_address
        and effect.target_address.path == (
            ("chapter", "7"),
            ("section", "48"),
            ("subsection", "1"),
        )
    )
    assert len(repeal_effects) == 1
    assert repeal_effects[0].source_instrument.enacted == "2011-01-13"
    assert repeal_effects[0].source_instrument.effective == "2011-02-01"
    subsection_timeline = master.timelines[
        LegalAddress(
            path=(("chapter", "7"), ("section", "48"), ("subsection", "1"))
        )
    ]
    assert "2011-02-01" in {version.effective for version in subsection_timeline.versions}
    item_timeline = master.timelines[
        LegalAddress(
            path=(
                ("chapter", "7"),
                ("section", "35"),
                ("subsection", "1"),
                ("paragraph", "12"),
            )
        )
    ]
    item_versions = {
        version.effective: irnode_to_text(version.content)
        for version in item_timeline.versions
    }
    assert "2011-02-01" in item_versions
    assert "kravnivå 8.1." in item_versions["2011-02-01"]


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_empty_replay_shells_are_typed_tombstone_residuals() -> None:
    """1992/1256 retains empty replay shells omitted by the SV oracle."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "1992/1256",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "1992/1256",
        master,
        text_scores=True,
        lang="sv",
        collect_event_rows=True,
    )
    for section_key in ("chapter:6/section:45", "chapter:13/section:221"):
        rows = [
            row
            for row in score.event_rows
            if row.section_key == section_key
            and row.kind == "unit_missing_right"
            and row.semantic_path[-1] in {"subsection:4", "subsection:5", "subsection:6"}
        ]
        assert len(rows) == 3
        assert all(row.comparison_disposition == "editorial" for row in rows)
        assert all(row.attribution_causes == ("SV_TOMBSTONE_PRESENTATION",) for row in rows)


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_real_sv_2011_535_does_not_repeal_untouched_chapter_members() -> None:
    """A fragmentary chapter carrier must not tombstone untouched sections."""

    from lawvm.tools.section_keys import extract_ir_sections

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2002/197",
        mode="legal_pit",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    replay_sections = extract_ir_sections(bench._comparison_ir(master))
    assert all(
        f"chapter:3/section:{number}" in replay_sections
        for number in (14, 15, 16, 18, 19)
    )
    assert any(
        finding.detail.get("reason_code")
        == "source_complete_chapter_omission_child_account_fragmentary_member"
        for finding in master.findings
        if (
            finding.kind == "ELAB.SOURCE_PATHOLOGY"
            and finding.source_statute == "2011/535"
        )
    )
@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
@pytest.mark.parametrize(
    ("statute_id", "section_key"),
    (("2006/1395", "section:2"), ("2002/15", "section:2")),
)
def test_sv_numeric_subitem_owner_projection_is_neutralized(
    statute_id: str,
    section_key: str,
) -> None:
    """Real shape witnesses are comparison-only and keep replay nesting."""

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        statute_id,
        mode="official_consolidation",
        diagnostic_replay=True,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        statute_id,
        master,
        text_scores=False,
        lang="sv",
        collect_event_rows=True,
    )
    section_events = [
        row for row in score.event_rows if row.section_key == section_key
    ]
    assert section_events
    assert {row.unit_kind for row in section_events} == {"item", "subitem"}
    assert all(row.comparison_disposition == "neutralized" for row in section_events)
    assert all(
        "SCAN.XML_INGEST_POSITIONAL_LABEL" in row.source_pathology_codes
        for row in section_events
    )

    penalized_keys, oracle_absent = bench.bench_penalized_section_keys(
        statute_id, master, lang="sv"
    )
    assert oracle_absent is False
    assert "section:2" not in penalized_keys

    def walk(node: IRNode):
        yield node
        yield from (child for child in node.children for child in walk(child))

    assert any(
        node.kind is IRNodeKind.SUBPARAGRAPH and node.children
        for node in walk(bench._comparison_ir(master))
    )


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_sv_2002_1000_future_fi_effect_is_typed_oracle_newer() -> None:
    """A future FI dotted repeal explains the SV wording event, not replay.

    The selected Swedish manifestation at 2007-02-15 already renders the
    2007/180 repeal notice, while the typed FI effect is effective 2007-02-22.
    The exact terminal-target join must therefore classify only that event as
    ``SV_ORACLE_NEWER``; it must not erase the source text or authorize a
    comparison neutralization.
    """

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2002/1000",
        mode="official_consolidation",
        diagnostic_replay=True,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": False,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    score = bench._semantic_section_score(
        "2002/1000",
        master,
        text_scores=False,
        lang="sv",
        collect_event_rows=True,
    )
    dotted = [
        row
        for row in score.event_rows
        if row.semantic_path
        == (
            "section:1",
            "subsection:3",
            "item:3",
            "subitem:2",
        )
    ]
    assert len(dotted) == 1
    assert dotted[0].attribution_causes == ("SV_ORACLE_NEWER",)
    assert dotted[0].comparison_disposition == "penalized"
    assert dict(dotted[0].terminal_evidence)["sv_source_manifestation_id"] == "2007/180"


@pytest.mark.skipif(
    not os.path.exists("data/finlex.farchive"),
    reason="Finlex corpus is not available",
)
def test_sv_2002_1126_repeal_shell_survives_temporary_source_expiry() -> None:
    """The real SV expression lane must retain the §4 repeal shells.

    2003/1112 carries a temporary source expiry, but its repeal of the §4
    children is permanent.  Before the core timeline fix, PIT materialization
    resurrected the old Swedish wording at the 2006-01-01 expiry boundary and
    the comparison classified it as a text change.  The replay/oracle seam now
    sees only the editorial repeal notices.
    """

    from lawvm.semantic.contracts import build_semantic_diff_support
    from lawvm.semantic.structure import (
        semantic_structure_from_ir,
        semantic_structure_from_oracle,
    )
    from lawvm.tools.section_keys import extract_ir_sections, extract_oracle_sections

    master, _warnings = bench._run_replay_with_bench_warning_capture(
        "2002/1126",
        mode="official_consolidation",
        diagnostic_replay=False,
        replay_kwargs={
            "quiet": True,
            "build_full_products": True,
            "include_attachment_supplements": True,
            "oracle_selector": bench._BENCH_CONSOLIDATED_SELECTOR,
        },
        lang="sv",
    )
    assert master.products.materialization_spec.as_of == "2006-01-01"
    replay_sections = extract_ir_sections(bench._comparison_ir(master))
    oracle_root = bench._bench_oracle_tree("2002/1126", lang="sv")
    assert oracle_root is not None
    oracle_sections = extract_oracle_sections(oracle_root)
    replay_section = replay_sections["section:4"]
    oracle_section = oracle_sections["section:4"]
    diff = build_semantic_diff_support(
        semantic_structure_from_ir(replay_section),
        semantic_structure_from_oracle(oracle_section, jurisdiction="sv"),
    )["semantic_diff"]

    assert diff["kind"] == "editorial_only"
    assert [event["kind"] for event in diff["events"]] == [
        "editorial_repeal_notice",
        "editorial_repeal_notice",
    ]


def test_score_one_propagates_unavailable_oracle_section_status(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            _DummyReplay(),
            Counter(),
        ),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *args, **kwargs: bench._empty_bench_semantic_score(
            -1.0,
            -1.0,
            comparison_status="NO_ORACLE_SECS",
        ),
    )

    result = bench._score_one_with_warning_summary("1961/302")

    assert result[:4] == ("1961/302", -1.0, "NO_ORACLE_SECS", -1.0)


def test_score_one_with_warning_summary_does_not_charge_stale_sv_oracle(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="2024/1011 eff 2025-03-01 > cutoff 2024-12-19"
                )
            ),
            Counter({"coverage_degraded": 1}),
        ),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *args, **kwargs: pytest.fail("stale SV oracle must not be scored"),
    )

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary(
        "2015/147", lang="sv"
    )

    assert (sid, sim, status, lev_sim) == ("2015/147", -1.0, "ORACLE_STALE", -1.0)
    assert counts["coverage_degraded"] == 1
    assert counts["oracle_commensurability:ORACLE_STALE"] == 1


def test_score_one_with_warning_summary_uses_typed_sv_commensurability(monkeypatch) -> None:
    from lawvm.replay_adjudication import OracleCommensurabilityStatus

    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="",
                    commensurability=SimpleNamespace(
                        language="sv",
                        status=OracleCommensurabilityStatus.SV_ORACLE_OLDER,
                    ),
                )
            ),
            Counter(),
        ),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *args, **kwargs: pytest.fail("non-commensurate SV oracle must not be scored"),
    )

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary(
        "2015/147", lang="sv"
    )

    assert (sid, sim, status, lev_sim) == (
        "2015/147",
        -1.0,
        "SV_ORACLE_OLDER",
        -1.0,
    )
    assert counts["oracle_commensurability:SV_ORACLE_OLDER"] == 1


def test_score_one_with_warning_summary_joins_typed_fi_commensurability(
    monkeypatch,
) -> None:
    """FI scoring keeps its denominator but persists the checkpoint join."""

    from lawvm.replay_adjudication import OracleCommensurabilityStatus

    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="",
                    commensurability=SimpleNamespace(
                        language="fi",
                        status=OracleCommensurabilityStatus.SV_ORACLE_NEWER,
                        checkpoint_proof=SimpleNamespace(
                            proof_id="fi.oracle_checkpoint.proof.v1:2000/1:test"
                        ),
                    ),
                )
            ),
            Counter(),
        ),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *args, **kwargs: bench._empty_bench_semantic_score(1.0, 1.0),
    )

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary(
        "2000/1", lang="fi"
    )

    assert (sid, sim, status, lev_sim) == ("2000/1", 1.0, "OK", 1.0)
    assert counts["oracle_commensurability:SV_ORACLE_NEWER"] == 1
    assert (
        counts["oracle_checkpoint_proof:fi.oracle_checkpoint.proof.v1:2000/1:test"]
        == 1
    )


def test_score_one_with_warning_summary_exports_events_for_noncommensurate_sv(
    monkeypatch,
) -> None:
    from lawvm.replay_adjudication import OracleCommensurabilityStatus

    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="",
                    commensurability=SimpleNamespace(
                        language="sv",
                        status=OracleCommensurabilityStatus.SV_ORACLE_NEWER,
                    ),
                )
            ),
            Counter(),
        ),
    )
    row = BenchSemanticDiffEventRow(
        work_id="2015/147",
        language="sv",
        state_coordinate="bench",
        section_key="section:1",
        event_id="e" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="wording_text_changed",
        semantic_path=("section:1",),
        match_basis="exact_label",
        unit_kind="section",
        unit_label="1",
        facet_kind="wording",
        left_text="FI wording",
        right_text="SV wording",
        left_badge="1 §",
        right_badge="1 §",
        oracle_diagnosis="",
        comparison_disposition="penalized",
    )
    calls: list[bool] = []

    def fake_semantic_score(
        sid,
        master,
        *,
        text_scores,
        lang="fi",
        collect_event_rows=False,
    ):
        calls.append(collect_event_rows)
        return bench._BenchSemanticScore(
            structural_similarity=0.2,
            adjusted_levenshtein_similarity=0.3,
            event_counts=Counter({"wording_text_changed": 2}),
            sv_attribution_cause_counts=Counter({"SV_SOURCE_EXPRESSION_CONTRADICTION": 1}),
            event_rows=(row,),
        )

    monkeypatch.setattr(bench, "_semantic_section_score", fake_semantic_score)
    event_rows: list[BenchSemanticDiffEventRow] = []

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary(
        "2015/147",
        lang="sv",
        semantic_event_rows_out=event_rows,
    )

    assert (sid, sim, status, lev_sim) == (
        "2015/147",
        -1.0,
        "SV_ORACLE_NEWER",
        -1.0,
    )
    assert calls == [True]
    assert event_rows == [row]
    assert counts["oracle_commensurability:SV_ORACLE_NEWER"] == 1
    assert counts["structural:wording_text_changed"] == 2
    assert counts["sv_attribution_cause:SV_SOURCE_EXPRESSION_CONTRADICTION"] == 1


def test_section_score_with_warning_summary_does_not_charge_stale_sv_oracle(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(oracle_suspect="stale oracle")
            ),
            Counter(),
        ),
    )
    monkeypatch.setattr(
        bench,
        "get_ground_truth",
        lambda *args, **kwargs: pytest.fail("stale SV oracle must not be read"),
    )

    sid, text_sim, section_sim, status, counts = bench._section_score_with_warning_summary(
        "2015/147", lang="sv"
    )

    assert (sid, text_sim, section_sim, status) == (
        "2015/147",
        -1.0,
        -1.0,
        "ORACLE_STALE",
    )
    assert counts["oracle_commensurability:ORACLE_STALE"] == 1


def test_section_score_with_warning_summary_exports_events_for_noncommensurate_sv(
    monkeypatch,
) -> None:
    from lawvm.replay_adjudication import OracleCommensurabilityStatus

    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="",
                    commensurability=SimpleNamespace(
                        language="sv",
                        status=OracleCommensurabilityStatus.SV_ORACLE_OLDER,
                    ),
                )
            ),
            Counter(),
        ),
    )
    row = BenchSemanticDiffEventRow(
        work_id="2015/147",
        language="sv",
        state_coordinate="bench",
        section_key="section:1",
        event_id="f" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="unit_missing_right",
        semantic_path=("section:1",),
        match_basis="unmatched",
        unit_kind="section",
        unit_label="1",
        facet_kind="wording",
        left_text="FI wording",
        right_text="",
        left_badge="1 §",
        right_badge="",
        oracle_diagnosis="",
        comparison_disposition="penalized",
    )

    def fake_semantic_score(
        sid,
        master,
        *,
        text_scores,
        lang="fi",
        collect_event_rows=False,
    ):
        assert text_scores is False
        assert collect_event_rows is True
        return bench._BenchSemanticScore(
            structural_similarity=0.1,
            adjusted_levenshtein_similarity=-1.0,
            event_counts=Counter({"unit_missing_right": 1}),
            event_rows=(row,),
        )

    monkeypatch.setattr(bench, "_semantic_section_score", fake_semantic_score)
    monkeypatch.setattr(
        bench,
        "get_ground_truth",
        lambda *args, **kwargs: pytest.fail(
            "non-commensurate SV section must not enter score computation"
        ),
    )
    event_rows: list[BenchSemanticDiffEventRow] = []

    sid, text_sim, section_sim, status, counts = (
        bench._section_score_with_warning_summary(
            "2015/147",
            lang="sv",
            semantic_event_rows_out=event_rows,
        )
    )

    assert (sid, text_sim, section_sim, status) == (
        "2015/147",
        -1.0,
        -1.0,
        "SV_ORACLE_OLDER",
    )
    assert event_rows == [row]
    assert counts["structural:unit_missing_right"] == 1


def test_score_one_with_warning_summary_classifies_missing_sv_expression(monkeypatch) -> None:
    from lawvm.finland.expression_lane import ExpressionLaneSourceMissing
    from lawvm.finland.language import FinlandExpressionLanguage

    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)

    def missing_expression(*args, **kwargs):
        raise ExpressionLaneSourceMissing(
            statute_id="2026/480",
            language=FinlandExpressionLanguage.SV,
        )

    monkeypatch.setattr(bench, "_run_replay_with_bench_warning_capture", missing_expression)

    sid, sim, status, lev_sim, counts = bench._score_one_with_warning_summary(
        "2004/301", lang="sv"
    )

    assert (sid, sim, status, lev_sim) == (
        "2004/301",
        -1.0,
        "SOURCE_UNAVAILABLE",
        -1.0,
    )
    assert counts["source_unavailable:expression_lane:sv:2026/480"] == 1


def test_score_one_with_warning_summary_can_skip_text_score(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda sid, *, mode, diagnostic_replay, replay_kwargs, lang="fi": (_DummyReplay(), Counter()),
    )
    def fake_semantic_score(sid, master, *, text_scores, lang="fi"):
        assert text_scores is False
        return bench._BenchSemanticScore(
            structural_similarity=0.9,
            adjusted_levenshtein_similarity=-1.0,
            event_counts=Counter(),
        )

    monkeypatch.setattr(bench, "_semantic_section_score", fake_semantic_score)

    sid, sim, status, lev_sim, _counts = bench._score_one_with_warning_summary(
        "2000/1",
        text_scores=False,
    )

    assert (sid, sim, status, lev_sim) == ("2000/1", 0.9, "OK", -1.0)


def test_run_benchmark_can_emit_diagnostic_summaries_for_persistence(monkeypatch) -> None:
    monkeypatch.setattr(
        bench,
        "_score_one_with_warning_summary",
        lambda sid, mode="official_consolidation", *, diagnostic_replay=False, fast=False, text_scores=True, lang="fi": (
            sid,
            0.9,
            "OK",
            0.95,
            {"coverage_degraded": 2},
        ),
    )
    diagnostics_out: dict[str, str] = {}

    results, _lev_sims = bench._run_benchmark(
        [(1, "2000/1")],
        verbose=False,
        workers=1,
        diagnostic_summaries_out=diagnostics_out,
    )

    assert results[0][:4] == (1, "2000/1", 0.9, "OK")
    assert diagnostics_out == {"2000/1": "  warnings: audit: coverage_degraded×2"}


def test_run_benchmark_can_skip_levenshtein_collection(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        bench,
        "_score_one_with_warning_summary",
        lambda sid, mode="official_consolidation", *, diagnostic_replay=False, fast=False, text_scores=True, lang="fi": (
            sid,
            0.9,
            "OK",
            -1.0,
            {},
        ),
    )

    results, lev_sims = bench._run_benchmark(
        [(1, "2000/1")],
        verbose=True,
        workers=1,
        text_scores=False,
    )

    assert results[0][:4] == (1, "2000/1", 0.9, "OK")
    assert lev_sims is None
    assert " lev " not in capsys.readouterr().out


def test_fi_bench_main_no_save_skips_persistence(tmp_path, monkeypatch, capsys) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text("amendments,statute_id\n1,2000/1\n", encoding="utf-8")
    def fake_run(*args, **kwargs):
        replay_elapsed = kwargs.get("replay_elapsed_out")
        assert replay_elapsed is not None
        replay_elapsed["2000/1"] = 0.1
        return ([(1, "2000/1", 0.9, "OK", 0.1)], None)

    monkeypatch.setattr(bench, "_run_benchmark", fake_run)
    monkeypatch.setattr(bench, "_show_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_worst", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_errors", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_load_verified_statutes", lambda: {})
    monkeypatch.setattr(bench, "_save_run", lambda *args, **kwargs: pytest.fail("run CSV should not be saved"))
    monkeypatch.setattr(bench, "_append_history", lambda *args, **kwargs: pytest.fail("history should not be appended"))
    monkeypatch.setattr(
        bench,
        "_write_bench_evidence_surface",
        lambda *args, **kwargs: pytest.fail("evidence should not be written"),
    )
    monkeypatch.setattr(
        bench,
        "_save_bench_diagnostic_sidecar",
        lambda *args, **kwargs: pytest.fail("diagnostics sidecar should not be written"),
    )

    bench.main(
        argparse.Namespace(
            corpus=str(corpus),
            label="nosave",
            top=5,
            no_save=True,
            no_text_scores=True,
            parallel=None,
        )
    )

    assert "Run not saved (--no-save)" in capsys.readouterr().out


def test_fi_bench_main_embeds_sv_semantic_event_tally(tmp_path, monkeypatch) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text("amendments,statute_id\n1,2000/1\n", encoding="utf-8")
    run_path = tmp_path / "run.csv"
    captured: dict[str, object] = {}
    row = BenchSemanticDiffEventRow(
        work_id="2000/1",
        language="sv",
        state_coordinate="2026-08-10",
        section_key="section:7",
        event_id="e" * 64,
        left_root_digest="a" * 64,
        right_root_digest="b" * 64,
        kind="unit_missing_left",
        semantic_path=("section:7",),
        match_basis="sequence_alignment",
        unit_kind="subsection",
        unit_label="1",
        facet_kind="",
        left_text="",
        right_text="sv body",
        left_badge="",
        right_badge="1 §",
        oracle_diagnosis="",
        comparison_disposition="neutralized",
    )

    def fake_run(*_args, **kwargs):
        kwargs["semantic_event_rows_out"]["2000/1"] = (row,)
        kwargs["replay_elapsed_out"]["2000/1"] = 0.1
        return ([(1, "2000/1", 0.9, "OK", 0.1)], None)

    def capture_evidence(**kwargs):
        captured.update(kwargs)
        return tmp_path / "run.evidence.json"

    monkeypatch.setattr(bench, "_run_benchmark", fake_run)
    monkeypatch.setattr(bench, "_show_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_worst", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_errors", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_load_verified_statutes", lambda: {})
    monkeypatch.setattr(bench, "_save_run", lambda *args, **kwargs: run_path)
    monkeypatch.setattr(bench, "_append_history", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_write_bench_evidence_surface", capture_evidence)
    monkeypatch.setattr(bench, "_save_bench_diagnostic_sidecar", lambda *args, **kwargs: None)

    bench.main(
        argparse.Namespace(
            corpus=str(corpus),
            label="sv-tally",
            top=5,
            no_save=False,
            no_text_scores=True,
            parallel=None,
            lang="sv",
        )
    )

    tally = cast(dict[str, object], captured["semantic_event_tally"])
    assert tally["language"] == "sv"
    assert tally["weighted_event_count"] == 1


@pytest.mark.parametrize(
    ("allowed_sids", "should_pass"),
    ((["2000/1"], True), (["2000/2"], False)),
)
def test_fi_bench_main_slow_override_is_exact_even_without_persistence(
    tmp_path,
    monkeypatch,
    capsys,
    allowed_sids,
    should_pass,
) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text(
        "amendments,statute_id\n1,2000/1\n1,2000/2\n",
        encoding="utf-8",
    )

    def fake_run(*_args, **kwargs):
        replay_elapsed = kwargs.get("replay_elapsed_out")
        assert replay_elapsed is not None
        replay_elapsed["2000/1"] = 10.01
        return ([(1, "2000/1", 0.9, "OK", 0.1)], None)

    monkeypatch.setattr(bench, "_run_benchmark", fake_run)
    monkeypatch.setattr(bench, "_show_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_worst", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_errors", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_load_verified_statutes", lambda: {})

    args = argparse.Namespace(
        corpus=str(corpus),
        label="exact-override",
        top=5,
        no_save=True,
        no_text_scores=True,
        parallel=None,
        allow_slow_replay=allowed_sids,
        slow_replay_justification="profiled exact row under controlled load",
    )
    if should_pass:
        bench.main(args)
        assert "OVERRIDDEN for exact statute IDs" in capsys.readouterr().err
    else:
        with pytest.raises(SystemExit) as exc:
            bench.main(args)
        assert exc.value.code == 2


def test_fi_bench_override_is_evidenced_but_not_appended_to_clean_history(
    tmp_path,
    monkeypatch,
) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text("amendments,statute_id\n1,2000/1\n", encoding="utf-8")
    run_path = tmp_path / "run.csv"
    evidence_kwargs: dict[str, object] = {}

    def fake_run(*_args, **kwargs):
        replay_elapsed = kwargs.get("replay_elapsed_out")
        assert replay_elapsed is not None
        replay_elapsed["2000/1"] = 10.01
        return ([(1, "2000/1", 0.9, "OK", 0.1)], None)

    def capture_evidence(**kwargs):
        evidence_kwargs.update(kwargs)
        return tmp_path / "run.evidence.json"

    monkeypatch.setattr(bench, "_run_benchmark", fake_run)
    monkeypatch.setattr(bench, "_show_summary", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_worst", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_errors", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_load_verified_statutes", lambda: {})
    monkeypatch.setattr(bench, "_save_run", lambda *args, **kwargs: run_path)
    monkeypatch.setattr(
        bench,
        "_append_history",
        lambda *args, **kwargs: pytest.fail(
            "an overridden run must not enter clean benchmark history"
        ),
    )
    monkeypatch.setattr(bench, "_write_bench_evidence_surface", capture_evidence)
    monkeypatch.setattr(
        bench,
        "_save_bench_diagnostic_sidecar",
        lambda *args, **kwargs: None,
    )

    bench.main(
        argparse.Namespace(
            corpus=str(corpus),
            label="exact-override",
            top=5,
            no_save=False,
            no_text_scores=True,
            parallel=None,
            allow_slow_replay=["2000/1"],
            slow_replay_justification="profiled exact row under controlled load",
        )
    )

    assert evidence_kwargs["performance_gate_status"] == "overridden"
    assert evidence_kwargs["performance_override_statute_ids"] == ("2000/1",)


def test_fi_bench_selection_as_of_arg_pins_run_horizon() -> None:
    args = argparse.Namespace(selection_as_of="2026-06-29")

    assert bench._fi_bench_selection_as_of(args).isoformat() == "2026-06-29"


def test_show_compare_warns_on_selection_horizon_mismatch(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)
    monkeypatch.setattr(
        bench,
        "_bench_tail_proof_summary",
        lambda _sid: {"display_primary_tier": "UNRESOLVED", "mixed_replay_risk": False},
    )

    old_csv = tmp_path / "20260629T2107_old.csv"
    new_csv = tmp_path / "20260701T1350_new.csv"
    old_csv.write_text("statute_id,similarity\n2010/1207,0.928571\n", encoding="utf-8")
    new_csv.write_text("statute_id,similarity\n2010/1207,0.714286\n", encoding="utf-8")
    old_csv.with_suffix(".evidence.json").write_text('{"selection_as_of":"2026-06-29"}\n', encoding="utf-8")
    new_csv.with_suffix(".evidence.json").write_text('{"selection_as_of":"2026-07-01"}\n', encoding="utf-8")

    bench._show_compare("old", "new", top=5)

    out = capsys.readouterr().out
    assert "Selection as-of: 2026-06-29 \u2192 2026-07-01" in out
    assert "different FI oracle-selection horizons" in out


def test_save_run_persists_diagnostics_summary_column(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "_runs_dir", lambda: tmp_path)

    path = bench._save_run(
        [(1, "2000/1", 0.9, "OK", 1.23)],
        "demo",
        "2026-05-12T12:00:00Z",
        lev_sims={"2000/1": 0.95},
        diagnostic_summaries={"2000/1": "  diagnostics: operative: ELAB.SOURCE_PATHOLOGY×1"},
    )

    rows = list(csv.DictReader(path.open(newline="")))
    assert rows[0]["diagnostics_summary"] == "  diagnostics: operative: ELAB.SOURCE_PATHOLOGY×1"
    assert rows[0]["lev_similarity"] == "0.950000"


def test_bench_tail_proof_summary_uses_display_tier_and_mixed_risk(monkeypatch) -> None:
    monkeypatch.setattr(
        "lawvm.tools.evidence.build_evidence_bundle",
        lambda sid, mode="legal_pit", include_bisect=True, **_kwargs: {
            "primary_proof_tier": "UNRESOLVED",
            "proof_claims": [{"kind": "trivially_empty"}],
            "strict_fail_reasons": ["APPLY.TREE_INVARIANT_VIOLATION"],
            "section_claims": [{"selected_kind": "replay_divergence"}],
        },
    )

    got = bench._bench_tail_proof_summary("2021/177")

    assert got["primary_proof_tier"] == "UNRESOLVED"
    assert got["display_primary_tier"] == "BENIGN_TRIVIALLY_EMPTY"
    assert got["mixed_replay_risk"] is True


def test_show_compare_annotates_rows_with_display_tier_and_mixed_risk(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        bench,
        "_load_run_by_label",
        lambda label: [("2000/1", 0.99), ("2000/2", 0.90)] if label == "old" else [("2000/1", 0.97), ("2000/2", 0.95)],
    )
    monkeypatch.setattr(
        bench,
        "_bench_tail_proof_summary",
        lambda sid: {
            "display_primary_tier": "PROVED_SOURCE_PATHOLOGY" if sid == "2000/1" else "BENIGN_TRIVIALLY_EMPTY",
            "mixed_replay_risk": sid == "2000/1",
        },
    )

    bench._show_compare("old", "new", top=20)

    out = capsys.readouterr().out
    assert "Regression display tiers:" in out
    assert "Improvement display tiers:" in out
    assert "2000/1" in out and "tier=PROVED_SOURCE_PATHOLOGY mixed=yes" in out
    assert "2000/2" in out and "tier=BENIGN_TRIVIALLY_EMPTY mixed=no" in out


def test_show_compare_only_classifies_changed_rows(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        bench,
        "_load_run_by_label",
        lambda label: [("same", 0.99), ("reg", 0.90)] if label == "old" else [("same", 0.99), ("reg", 0.88)],
    )
    seen: list[str] = []

    def fake_summary(sid: str) -> dict[str, object]:
        seen.append(sid)
        return {"display_primary_tier": "PROVED_SOURCE_PATHOLOGY", "mixed_replay_risk": False}

    monkeypatch.setattr(bench, "_bench_tail_proof_summary", fake_summary)

    bench._show_compare("old", "new", top=20)

    _ = capsys.readouterr().out
    assert seen == ["reg"]


def test_show_compare_top_limits_displayed_classifications(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        bench,
        "_load_run_by_label",
        lambda label: [("a", 0.90), ("b", 0.80), ("same", 0.75)] if label == "old" else [("a", 0.88), ("b", 0.70), ("same", 0.75)],
    )
    seen: list[str] = []

    def fake_summary(sid: str) -> dict[str, object]:
        seen.append(sid)
        return {"display_primary_tier": "PROVED_SOURCE_PATHOLOGY", "mixed_replay_risk": False}

    monkeypatch.setattr(bench, "_bench_tail_proof_summary", fake_summary)

    bench._show_compare("old", "new", top=1)

    out = capsys.readouterr().out
    assert 'Showing worst 1/2 regressions by error delta' in out
    assert seen == ["b"]


def test_oracle_stale_adjusted_stats_excludes_stale_rows(monkeypatch) -> None:
    monkeypatch.setattr(
        bench,
        "_run_oracle_checks_parallel",
        lambda sids, workers, mode="official_consolidation", progress=False: {
            "2004/1037": {"top_diagnosis": "ORACLE_STALE"},
            "2012/916": {"top_diagnosis": "REPLAY_MISSING"},
            "1993/1501": {"top_diagnosis": "EDITORIAL_CONVENTION"},
        },
    )

    stats = bench._oracle_stale_adjusted_stats(
        [
            (1, "2004/1037", 0.55, "OK", 0.1),
            (2, "2012/916", 0.68, "OK", 0.1),
            (3, "1993/1501", 0.61, "OK", 0.1),
        ],
        workers=2,
    )

    assert stats is not None
    assert stats["n"] == 2
    assert stats["excluded"] == ["2004/1037"]
    assert stats["oracle_checked"] == 3
    assert stats["mean"] == pytest.approx((0.68 + 0.61) / 2)


def test_show_summary_prints_oracle_aware_headline(capsys) -> None:
    bench._show_summary(
        [
            (1, "2004/1037", 0.55, "OK", 0.1),
            (2, "2012/916", -1.0, "SV_ORACLE_NEWER", 0.1),
        ],
        "demo",
        oracle_stale_adjusted={"mean": 0.68, "excluded": ["2004/1037"], "n": 1},
    )

    out = capsys.readouterr().out
    assert "Oracle-aware mean error" in out
    assert "Raw mean error" in out
    assert "Row statuses: OK=1, SV_ORACLE_NEWER=1" in out


def test_show_summary_does_not_report_zero_scored_rows_as_100_percent_error(capsys) -> None:
    bench._show_summary(
        [(1, "2015/147", -1.0, "ORACLE_STALE", 0.1)],
        "sv-demo",
    )

    out = capsys.readouterr().out
    assert "0 scored" in out
    assert "Mean error : n/a" in out
    assert "100.00%" not in out


def test_show_errors_treats_unavailable_oracle_statuses_as_excluded(capsys) -> None:
    rows = [
        (5, "1996/195", -1.0, "NO_ORACLE_TREE", 0.1),
        (7, "1961/302", -1.0, "NO_ORACLE_SECS", 0.1),
    ]
    bench._show_summary(rows, "sv-demo")
    bench._show_errors(rows)

    out = capsys.readouterr().out
    assert "0 scored  crashed: 0  excluded(no oracle/source): 2" in out
    assert "=== EXCLUDED (2 statute(s)" in out
    assert "=== ERRORS" not in out


# ---------------------------------------------------------------------------
# FI unified-summary env-var gate (default = legacy output unchanged)
# ---------------------------------------------------------------------------


def test_fi_unified_summary_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv(bench._FI_BENCH_UNIFIED_ENV, raising=False)
    assert bench._fi_bench_unified_enabled() is False


def test_fi_unified_summary_enabled_by_env(monkeypatch) -> None:
    for truthy in ("1", "true", "YES", "on"):
        monkeypatch.setenv(bench._FI_BENCH_UNIFIED_ENV, truthy)
        assert bench._fi_bench_unified_enabled() is True
    monkeypatch.setenv(bench._FI_BENCH_UNIFIED_ENV, "0")
    assert bench._fi_bench_unified_enabled() is False


def test_fi_unit_results_from_rows_maps_axes_and_statuses() -> None:
    from lawvm.core.bench_contract import BenchStatus

    flat = [
        ("2004/1037", 0.9, "OK"),  # scored, text-only
        ("2012/916", -1.0, "NO_TRUTH"),  # non-scored exclusion
        ("1996/195", -1.0, "NO_ORACLE_TREE"),  # typed unavailable comparison
        ("1961/302", -1.0, "NO_ORACLE_SECS"),  # typed empty comparison
        ("1998/238", -1.0, "BLOCKED_RESIDUAL"),  # preserved blocker receipt
        ("2018/1", -1.0, "SOURCE_UNAVAILABLE"),  # non-scored exclusion
        ("2020/5", -1.0, "ValueError: boom"),  # genuine crash
    ]
    units = bench._fi_unit_results_from_rows(flat)
    by_id = {u.unit_id: u for u in units}

    scored = by_id["2004/1037"]
    assert scored.bench_unit_status is BenchStatus.SCORED
    assert scored.text_err == pytest.approx(0.1)
    assert scored.structural_err is None  # no section score on a text-only run
    assert by_id["2012/916"].bench_unit_status is BenchStatus.NO_TRUTH
    assert by_id["1996/195"].bench_unit_status is BenchStatus.NO_TRUTH
    assert by_id["1961/302"].bench_unit_status is BenchStatus.NO_TRUTH
    assert by_id["2018/1"].bench_unit_status is BenchStatus.SOURCE_UNAVAILABLE
    blocked = by_id["1998/238"]
    assert blocked.bench_unit_status is BenchStatus.BLOCKED_RESIDUAL
    assert blocked.witnesses == ("BLOCKED_RESIDUAL",)
    crash = by_id["2020/5"]
    assert crash.bench_unit_status is BenchStatus.CRASH
    assert crash.witnesses == ("ValueError: boom",)


def test_fi_unit_results_fold_in_section_structural_axis() -> None:
    # When section scoring ran, the structural axis is the worse axis and binds
    # the worst-of headline (Liebig): section 0.80 (20% err) > text 0.95 (5% err).
    flat = [("2004/1037", 0.95, "OK")]
    units = bench._fi_unit_results_from_rows(flat, section_sims={"2004/1037": 0.80})
    u = units[0]
    assert u.structural_err == pytest.approx(0.20)
    assert u.text_err == pytest.approx(0.05)
    assert u.headline_error() == pytest.approx(0.20)


def _drive_fi_main(monkeypatch, tmp_path):
    corpus = tmp_path / "corpus.csv"
    corpus.write_text("amendments,statute_id\n1,2000/1\n", encoding="utf-8")
    def fake_run(*args, **kwargs):
        replay_elapsed = kwargs.get("replay_elapsed_out")
        assert replay_elapsed is not None
        replay_elapsed["2000/1"] = 0.1
        return ([(1, "2000/1", 0.9, "OK", 0.1)], None)

    monkeypatch.setattr(bench, "_run_benchmark", fake_run)
    monkeypatch.setattr(bench, "_show_worst", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_show_errors", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_load_verified_statutes", lambda: {})
    monkeypatch.setattr(bench, "_save_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_append_history", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_write_bench_evidence_surface", lambda *args, **kwargs: None)
    monkeypatch.setattr(bench, "_save_bench_diagnostic_sidecar", lambda *args, **kwargs: None)
    bench.main(
        argparse.Namespace(
            corpus=str(corpus),
            label="gate",
            top=5,
            no_save=True,
            no_text_scores=True,
            parallel=None,
        )
    )


def test_fi_main_default_output_has_no_unified_summary(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.delenv(bench._FI_BENCH_UNIFIED_ENV, raising=False)
    _drive_fi_main(monkeypatch, tmp_path)
    out = capsys.readouterr().out
    # Legacy summary is present; the unified summary is NOT (default unchanged).
    assert "=== BENCHMARK SUMMARY" in out
    assert "UNIFIED BENCH SUMMARY" not in out


def test_fi_main_unified_summary_renders_under_env_var(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv(bench._FI_BENCH_UNIFIED_ENV, "1")
    _drive_fi_main(monkeypatch, tmp_path)
    out = capsys.readouterr().out
    # Both summaries present: legacy unchanged AND the opt-in unified headline.
    assert "=== BENCHMARK SUMMARY" in out
    assert "=== UNIFIED BENCH SUMMARY" in out
    assert "jurisdiction=fi" in out
    assert "1 scored" in out
    assert "Mean error : 10.00%" in out


def test_fi_unified_summary_render_is_gated_and_meaningful(capsys) -> None:
    # The render path itself (gating is exercised in main; here we assert the
    # rendered headline carries the worst-of mean error + partition + honesty).
    flat = [
        ("a", 0.90, "OK"),  # text 10% err
        ("b", -1.0, "NO_TRUTH"),  # excluded
        ("c", -1.0, "boom"),  # crash
    ]
    bench._show_unified_summary_fi(flat, "demo")
    out = capsys.readouterr().out
    assert "=== UNIFIED BENCH SUMMARY" in out
    assert "jurisdiction=fi" in out
    assert "1 scored" in out
    assert "crashed: 1" in out
    assert "excluded(non-scored): 1" in out
    assert "Mean error : 10.00%" in out
