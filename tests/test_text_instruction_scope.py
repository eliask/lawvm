from __future__ import annotations

from dataclasses import replace

import pytest

from lawvm.core.text_instruction_scope import (
    DeclaredTextInstructionPopulation,
    ObservedTextInstructionPopulation,
    SourceUnitCharSpan,
    TextInstructionOccurrenceSourceBinding,
    TextInstructionScopeError,
    TextSourceInstructionOccurrence,
    canonical_text_hash,
    validate_text_instruction_scope,
)
from lawvm.core.source_read_result import SourceReadProduced
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.pilot_text_occurrence import (
    FiPilotOccurrenceScope,
    build_fi_2000_1021_occurrence_scope,
)
from lawvm.substrate.source import SourceUnit


def _pilot() -> FiPilotOccurrenceScope:
    staged = get_corpus_store().read_source_staged("2000/1021")
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    assert staged.evidence.witnesses
    assert staged.authority.source_admission is not None
    result = build_fi_2000_1021_occurrence_scope(
        staged.value.data,
        staged_source_witness=staged.evidence.witnesses[0],
        source_admission=staged.authority.source_admission,
    )
    assert type(result) is FiPilotOccurrenceScope
    return result


def _validate(
    pilot: FiPilotOccurrenceScope,
    *,
    declared: DeclaredTextInstructionPopulation | None = None,
    observed: ObservedTextInstructionPopulation | None = None,
    bindings: tuple[TextInstructionOccurrenceSourceBinding, ...] | None = None,
):
    return validate_text_instruction_scope(
        source_unit=pilot.source_unit,
        source_bundle_version=pilot.source_bundle_version,
        source_witness_record=pilot.source_witness_record,
        declared=declared or pilot.declared_population,
        observed=observed or pilot.observed_population,
        bindings=bindings if bindings is not None else (pilot.binding,),
    )


def test_occurrence_identity_is_only_source_unit_span_and_text_kind() -> None:
    pilot = _pilot()
    occurrence = pilot.binding.occurrence
    assert occurrence.to_canonical_dict() == {
        "source_unit_id": pilot.source_unit.source_unit_id,
        "instruction_unit_kind": "text_instruction_container",
        "coordinate": {
            "coordinate_kind": "unicode_codepoint_span",
            "start": 0,
            "end": len(pilot.source_unit.canonical_text),
        },
        "occurrence_id": occurrence.occurrence_id,
    }
    encoded = str(occurrence.to_canonical_dict())
    assert "1995/283" not in encoded
    assert "replace" not in encoded.lower()
    assert "op_" not in encoded


def test_span_is_nonempty_half_open_unicode_coordinate() -> None:
    with pytest.raises(TextInstructionScopeError):
        SourceUnitCharSpan(0, 0)
    with pytest.raises(TextInstructionScopeError):
        SourceUnitCharSpan(-1, 1)
    with pytest.raises(TextInstructionScopeError):
        SourceUnitCharSpan(True, 1)  # type: ignore[arg-type]


def test_clean_account_is_still_explicitly_non_authorizing() -> None:
    result = _pilot().scope_validation
    assert result.supplied_populations_reconciled
    assert not result.authorizes_mutation
    assert not result.grants_execution_permit
    assert not result.effect_execution_authorization
    assert not result.proves_candidate_population_complete
    assert not result.reliance_denominator_eligible


def test_declared_shortfall_is_owned() -> None:
    pilot = _pilot()
    observed = ObservedTextInstructionPopulation(
        enumeration_rule_id=pilot.observed_population.enumeration_rule_id,
        enumeration_rule_version=pilot.observed_population.enumeration_rule_version,
        occurrences=(),
    )
    result = _validate(pilot, observed=observed, bindings=())
    assert not result.supplied_populations_reconciled
    assert result.shortfall_occurrence_ids == (pilot.binding.occurrence.occurrence_id,)
    assert any(issue.code == "source_occurrence_shortfall" for issue in result.issues)


def test_observed_surplus_is_owned() -> None:
    pilot = _pilot()
    declared = DeclaredTextInstructionPopulation(
        declaration_rule_id=pilot.declared_population.declaration_rule_id,
        declaration_rule_version=pilot.declared_population.declaration_rule_version,
        expected_occurrence_count=0,
        occurrences=(),
    )
    result = _validate(pilot, declared=declared)
    assert not result.supplied_populations_reconciled
    assert result.surplus_occurrence_ids == (pilot.binding.occurrence.occurrence_id,)
    assert any(issue.code == "source_occurrence_surplus" for issue in result.issues)


def test_duplicate_observation_is_not_deduplicated_silently() -> None:
    pilot = _pilot()
    occurrence = pilot.binding.occurrence
    observed = ObservedTextInstructionPopulation(
        enumeration_rule_id=pilot.observed_population.enumeration_rule_id,
        enumeration_rule_version=pilot.observed_population.enumeration_rule_version,
        occurrences=(occurrence, occurrence),
    )
    result = _validate(pilot, observed=observed)
    assert not result.supplied_populations_reconciled
    assert any(issue.code == "observed_occurrence_duplicate" for issue in result.issues)


def test_missing_and_duplicate_bindings_are_owned() -> None:
    pilot = _pilot()
    missing = _validate(pilot, bindings=())
    duplicate = _validate(pilot, bindings=(pilot.binding, pilot.binding))
    assert any(issue.code == "occurrence_binding_cardinality" for issue in missing.issues)
    assert any(issue.code == "occurrence_binding_cardinality" for issue in duplicate.issues)


def test_out_of_bounds_span_is_a_semantic_issue_not_a_silent_clip() -> None:
    pilot = _pilot()
    occurrence = TextSourceInstructionOccurrence(
        source_unit_id=pilot.source_unit.source_unit_id,
        span=SourceUnitCharSpan(0, len(pilot.source_unit.canonical_text) + 1),
    )
    declared = DeclaredTextInstructionPopulation(
        declaration_rule_id="test_out_of_bounds_declaration",
        declaration_rule_version="v1",
        expected_occurrence_count=1,
        occurrences=(occurrence,),
    )
    observed = ObservedTextInstructionPopulation(
        enumeration_rule_id="test_out_of_bounds_enumeration",
        enumeration_rule_version="v1",
        occurrences=(occurrence,),
    )
    binding = TextInstructionOccurrenceSourceBinding(
        occurrence=occurrence,
        source_bundle_version_id=pilot.source_bundle_version.source_bundle_version_id,
        source_witness_record_leaf_hash=pilot.source_witness_record.record_leaf_hash,
        canonical_text_hash=canonical_text_hash(pilot.source_unit.canonical_text),
        extraction_rule_id="test_extraction",
        extraction_rule_version="v1",
        enumeration_rule_id="test_out_of_bounds_enumeration",
        enumeration_rule_version="v1",
    )
    result = _validate(pilot, declared=declared, observed=observed, bindings=(binding,))
    assert any(issue.code == "occurrence_span_out_of_bounds" for issue in result.issues)


def test_binding_must_name_exact_text_bundle_witness_and_enumerator() -> None:
    pilot = _pilot()
    bad = replace(
        pilot.binding,
        canonical_text_hash="sha256:" + "1" * 64,
        enumeration_rule_id="different_enumerator",
    )
    result = _validate(pilot, bindings=(bad,))
    codes = {issue.code for issue in result.issues}
    assert "occurrence_binding_text_mismatch" in codes
    assert "occurrence_binding_enumerator_mismatch" in codes


def test_stale_occurrence_identity_is_rejected_at_hostile_boundary() -> None:
    pilot = _pilot()
    occurrence = pilot.binding.occurrence
    object.__setattr__(occurrence, "occurrence_id", "sha256:" + "f" * 64)
    with pytest.raises(TextInstructionScopeError, match="cached identity is stale"):
        ObservedTextInstructionPopulation(
            enumeration_rule_id="test_stale",
            enumeration_rule_version="v1",
            occurrences=(occurrence,),
        )


def test_declared_expected_cardinality_blocks_symmetric_omission() -> None:
    pilot = _pilot()
    declared = DeclaredTextInstructionPopulation(
        declaration_rule_id="test_expected_one",
        declaration_rule_version="v1",
        expected_occurrence_count=1,
        occurrences=(),
    )
    observed = ObservedTextInstructionPopulation(
        enumeration_rule_id="test_observed_empty",
        enumeration_rule_version="v1",
        occurrences=(),
    )
    result = _validate(pilot, declared=declared, observed=observed, bindings=())
    assert not result.supplied_populations_reconciled
    assert any(
        issue.code == "declared_population_cardinality_mismatch"
        for issue in result.issues
    )


def test_nested_source_unit_subclass_cannot_forge_witness_projection() -> None:
    pilot = _pilot()

    class EvilSourceUnit(SourceUnit):
        honest_id = pilot.source_unit.source_unit_id
        honest_projection = pilot.source_unit.to_canonical_dict()

        @property
        def source_unit_id(self) -> str:
            return self.honest_id

        def to_canonical_dict(self):
            return self.honest_projection

    honest = pilot.source_unit
    evil = EvilSourceUnit(
        manifestation_id=honest.manifestation_id,
        source_record_id=honest.source_record_id,
        work_id=honest.work_id,
        source_role=honest.source_role,
        extraction_profile=honest.extraction_profile,
        canonical_text="HIDDEN DIFFERENT SOURCE TEXT",
        source_locator=honest.source_locator,
        text_profile=honest.text_profile,
        semantic_metadata=honest.semantic_metadata,
        normalization_facts=honest.normalization_facts,
        schema=honest.schema,
    )
    forged = SourceWitnessRecord(
        source_record=pilot.source_record,
        source_unit=evil,
        manifestation=pilot.manifestation,
        lane_selection=pilot.source_witness_record.lane_selection,
    )
    assert forged.record_leaf_hash == pilot.source_witness_record.record_leaf_hash
    with pytest.raises(TextInstructionScopeError, match="must be exactly SourceUnit"):
        validate_text_instruction_scope(
            source_unit=pilot.source_unit,
            source_bundle_version=pilot.source_bundle_version,
            source_witness_record=forged,
            declared=pilot.declared_population,
            observed=pilot.observed_population,
            bindings=(pilot.binding,),
        )


def test_recursive_source_metadata_is_typed_fail_closed() -> None:
    pilot = _pilot()
    metadata = pilot.source_unit.semantic_metadata
    assert type(metadata) is dict
    metadata["cycle"] = metadata
    with pytest.raises(TextInstructionScopeError, match="recursive JSON container"):
        _validate(pilot)


def test_shared_json_container_alias_is_typed_fail_closed() -> None:
    pilot = _pilot()
    metadata = pilot.source_unit.semantic_metadata
    assert type(metadata) is dict
    shared = ["bounded"]
    metadata["alias_a"] = shared
    metadata["alias_b"] = shared
    with pytest.raises(TextInstructionScopeError, match="repeats a JSON container identity"):
        _validate(pilot)
