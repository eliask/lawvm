"""Negative guard-liveness: successor residual carriers expose no generic with_fields.

The successor-residual design review §8:
residuals, projection rows, manifests, population snapshots, and flat export
rows must not advertise an untyped patch bag. Rebuild at the projection or
diagnostic owner instead.

Evidence only. Does not authorize replay.
"""


import pytest
import dataclasses

from lawvm.core.identity_ledger import IdentityNotComputedReport
from lawvm.core.operation_account import DeclaredFootprint
from lawvm.core.provision_identity import (
    IdentityComputationStatus,
    IdentityNotComputedResidual,
    OccupancyBindingStatus,
    SelectionDisposition,
)
from lawvm.core.text_instruction_scope import (
    DeclaredTextInstructionPopulation,
    ObservedTextInstructionPopulation,
    SourceUnitCharSpan,
    TextInstructionOccurrenceSourceBinding,
    TextInstructionScopeValidation,
    TextSourceInstructionOccurrence,
    canonical_text_hash,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.selection import (
    FiniteSelectionCell,
    FiniteSelectionInterval,
    FiniteSelectionRow,
    FiniteSelectionStatus,
)
from lawvm.substrate.transition_graph_interlinks import LawvmInterlinkRow
from lawvm.substrate.verification_identity import (
    CorpusSourceEntry,
    CorpusSourceEntryManifest,
)

_UNIT_ID = canonical_text_hash("successor-s3-synthetic-unit")

def _occurrence() -> TextSourceInstructionOccurrence:
    return TextSourceInstructionOccurrence(
        source_unit_id=_UNIT_ID,
        span=SourceUnitCharSpan(0, 4),
    )


def _assert_no_with_fields(carrier: object) -> None:
    cls = type(carrier)
    assert "with_fields" not in cls.__dict__
    assert not hasattr(carrier, "with_fields")
    with pytest.raises(AttributeError):
        object.__getattribute__(carrier, "with_fields")


def test_text_source_instruction_occurrence_rejects_generic_patch() -> None:
    _assert_no_with_fields(_occurrence())


def test_declared_text_instruction_population_rejects_generic_patch() -> None:
    carrier = DeclaredTextInstructionPopulation(
        declaration_rule_id="decl.v1",
        declaration_rule_version="1",
        expected_occurrence_count=1,
        occurrences=(_occurrence(),),
    )
    _assert_no_with_fields(carrier)


def test_observed_text_instruction_population_rejects_generic_patch() -> None:
    carrier = ObservedTextInstructionPopulation(
        enumeration_rule_id="enum.v1",
        enumeration_rule_version="1",
        occurrences=(_occurrence(),),
    )
    _assert_no_with_fields(carrier)


def test_text_instruction_occurrence_source_binding_rejects_generic_patch() -> None:
    root = leaf_hash("succ-s3-bind", {"n": 1})
    carrier = TextInstructionOccurrenceSourceBinding(
        occurrence=_occurrence(),
        source_bundle_version_id=root,
        source_witness_record_leaf_hash=root,
        canonical_text_hash=root,
        extraction_rule_id="extract.v1",
        extraction_rule_version="1",
        enumeration_rule_id="enum.v1",
        enumeration_rule_version="1",
    )
    _assert_no_with_fields(carrier)


def test_text_instruction_scope_validation_rejects_generic_patch() -> None:
    root = leaf_hash("succ-s3-scope", {"n": 1})
    carrier = TextInstructionScopeValidation(
        declared_population_root=root,
        observed_population_root=root,
        source_bundle_version_id=root,
        source_witness_record_leaf_hash=root,
        occurrence_binding_ids=(),
        accounted_occurrence_ids=(),
        shortfall_occurrence_ids=(),
        surplus_occurrence_ids=(),
        issues=(),
    )
    _assert_no_with_fields(carrier)


def test_identity_not_computed_report_rejects_generic_patch() -> None:
    residual = IdentityNotComputedResidual(
        owner_name="occupancy",
        subject="node-1",
        target_locator=None,
        selection_disposition=SelectionDisposition.SELECTED,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        evidence_refs=("evidence-a",),
    )
    carrier = IdentityNotComputedReport(
        owner_name="occupancy",
        subject="node-1",
        identity_status=IdentityComputationStatus.IDENTITY_NOT_COMPUTED,
        selection_disposition=SelectionDisposition.SELECTED,
        occupancy_status=OccupancyBindingStatus.NOT_COMPUTED,
        residuals=(residual,),
        lineage_event_count=0,
        lineage_residual_count=0,
        evidence_refs=("evidence-a",),
    )
    _assert_no_with_fields(carrier)


def test_declared_footprint_rejects_generic_patch() -> None:
    carrier = DeclaredFootprint(target_paths=((("section", "1"),),))
    _assert_no_with_fields(carrier)


def test_finite_selection_row_rejects_generic_patch() -> None:
    interval = FiniteSelectionInterval(start="2020-01-01", end="2021-01-01")
    cell = FiniteSelectionCell(
        work_id="w",
        profile_id="p",
        profile_content_id="pc",
        branch_id="b",
        address_id="a",
        scope_query_id="q",
        effect_interval=interval,
        account_interval=interval,
        source_policy_id="sp",
    )
    carrier = FiniteSelectionRow(
        cell=cell,
        status=FiniteSelectionStatus.ABSENT,
        candidate_set_id="cs",
    )
    _assert_no_with_fields(carrier)


def test_corpus_source_entry_manifest_rejects_generic_patch() -> None:
    entry = CorpusSourceEntry(
        source_key="fi:act:2023/127",
        source_role="affected",
        relative_path="fi/2023/127.xml",
        raw_witness_hash="sha256:" + ("a" * 64),
        byte_length=11,
    )
    carrier = CorpusSourceEntryManifest(
        manifest_label="fi.fixture.entries.v1",
        entries=(entry,),
    )
    _assert_no_with_fields(carrier)


def test_lawvm_interlink_row_rejects_generic_patch() -> None:
    carrier = LawvmInterlinkRow(
        interlink_id="link-1",
        source_jurisdiction="fi",
        source_work_kind="act",
        source_local_id="2023/127",
        source_work_id="fi:2023/127",
        source_locator=None,
        surface_text="1 §",
        surface_kind="reference",
        role="citation",
        target_jurisdiction="fi",
        target_work_kind="act",
        target_local_id="2020/1",
        target_work_id="fi:2020/1",
        target_locator=None,
        target_url=None,
        candidate_work_ids=None,
        resolution_status="resolved",
        resolution_confidence="exact",
        resolver_id="resolver.v1",
        source_artifact_id=None,
        source_span_byte_offset=None,
        source_span_byte_len=None,
        rendered_statute_id=None,
        rendered_effective_date=None,
        rendered_address=None,
        rendered_segment_index=None,
        rendered_char_start=None,
        rendered_char_end=None,
        valid_at_start=None,
        valid_at_end=None,
        detail_json="{}",
    )
    _assert_no_with_fields(carrier)
    assert carrier.resolution_confidence == "exact"

    sql_mapping = {
        field.name: getattr(carrier, field.name)
        for field in dataclasses.fields(carrier)
    }
    sql_mapping["confidence"] = sql_mapping.pop("resolution_confidence")
    decoded = LawvmInterlinkRow.from_mapping(sql_mapping)
    assert decoded.resolution_confidence == "exact"


@pytest.mark.parametrize(
    "cls",
    (
        TextSourceInstructionOccurrence,
        DeclaredTextInstructionPopulation,
        ObservedTextInstructionPopulation,
        TextInstructionOccurrenceSourceBinding,
        TextInstructionScopeValidation,
        IdentityNotComputedReport,
        DeclaredFootprint,
        FiniteSelectionRow,
        CorpusSourceEntryManifest,
        LawvmInterlinkRow,
    ),
)
def test_successor_s3_carrier_types_have_no_with_fields_method(cls: type) -> None:
    assert "with_fields" not in cls.__dict__
    assert not hasattr(cls, "with_fields")
