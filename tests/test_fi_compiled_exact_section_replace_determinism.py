"""Occurrence and account determinism witnesses.

The fixtures in this module are already-typed source/member facts.  They do
not invoke a parser, source model, target resolver, or replay state.  Keeping
the fixture at that waist makes these tests useful for the adapter's identity
and commitment algebra rather than for an upstream acquisition path.
"""

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

import lawvm.finland.amendment_member_effect as member_effect
from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
)
from lawvm.core.expression_account import (
    ExpressionAddressRef,
    LanguageTag,
    LegalExpressionRef,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_witness import DigestWitness
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadBindingObservation,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupObservation,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupQuery,
    FinlandMemberPayloadLookupTerminal,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace import (
    CompiledExactSectionReplace,
    ConservedUpstreamResidual,
    ConservedUpstreamResidualKind,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledOccurrenceIntrinsicCollision,
    NonPositiveMember,
    _success_pairs,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceDisagreementCode,
    _VerificationFailure,
    _canonical_bytes,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceEqualityRule,
    FinlandExactReplaceIdempotenceProposition,
    FinlandExactReplaceTargetKind,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionScope,
    SourceExpressionScopeKind,
    source_expression_member_root,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBinding,
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceByteSpan,
    FinlandSourceCoordinateCoverage,
    FinlandSourceCoordinateMember,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
    FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
    FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceRevisionPhysicalOccurrence,
    FinlandSourceStructuralAnchor,
)
from lawvm.substrate.canonical_json import CanonicalJsonError, canonical_json_bytes


def _digest(fill: str) -> str:
    return "sha256:" + fill * 64


def _request(
    *,
    affecting_work_id: str = "2099/17",
    affected_work_id: str = "2098/11",
    labels: tuple[str, ...] = ("7",),
) -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        labels=labels,
    )


def _formula_account(
    request: FinlandSourceFormulaOccurrenceRequest,
    *,
    label: str,
    source_witness_record_leaf_hash: str | None = None,
) -> FinlandSourceFormulaOccurrenceAccount:
    revision_id = _digest("a")
    witness_root = source_witness_record_leaf_hash or _digest("b")
    coordinate_root = _digest("c")
    source_node = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        text="source witness",
    )
    occurrence = FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=f"synthetic-coordinate-{label}",
        source_revision_id=revision_id,
        manifestation_id=f"synthetic-manifestation-{label}",
        source_anchor=SourceAnchor(
            source_artifact_id=request.profile.source_artifact_id,
            byte_offset=0,
            byte_len=1,
            quote_hash=_digest("d"),
        ),
        structural_anchor=FinlandSourceStructuralAnchor.from_node(
            source_node,
            address_path=(("section", label),),
        ),
        extraction_profile_id=FINLAND_SOURCE_FORMULA_EXTRACTION_PROFILE,
        construction_family=FINLAND_SOURCE_FORMULA_CONSTRUCTION_FAMILY,
        occurrence_discriminator=FINLAND_SOURCE_FORMULA_OCCURRENCE_DISCRIMINATOR,
        disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
        source_evidence_refs=(witness_root, coordinate_root),
        detail="synthetic verified source occurrence",
        source_xml_path=(("section", label),),
    )
    return FinlandSourceFormulaOccurrenceAccount(
        occurrence=occurrence,
        disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
        coverage=FinlandSourceCoordinateCoverage(1, 1, 0),
        source_witness_record_leaf_hash=witness_root,
        coordinate_observation_root=coordinate_root,
        detail="synthetic verified formula account",
    )


def _synthetic_population(
    *,
    labels: tuple[str, ...] = ("7",),
    source_byte_offset: int = 100,
    quote_fill: str = "d",
    payload_attrs: dict[str, str] | None = None,
    with_excess: bool = False,
    invalid_input_commitments: tuple[FinlandMemberInvalidInputCommitment, ...] = (),
    affecting_work_id: str = "2099/17",
    affected_work_id: str = "2098/11",
    source_witness_record_leaf_hash: str | None = None,
) -> FinlandAmendmentMemberEffectPopulation:
    request = _request(
        affecting_work_id=affecting_work_id,
        affected_work_id=affected_work_id,
        labels=labels,
    )
    formula_account = _formula_account(
        request,
        label=labels[0],
        source_witness_record_leaf_hash=source_witness_record_leaf_hash,
    )
    source_expression_root = _digest("e")
    coordinate_observation_root = formula_account.coordinate_observation_root
    assert coordinate_observation_root is not None
    scope = SourceExpressionScope(SourceExpressionScopeKind.UNSPECIFIED)
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []

    for source_order, label in enumerate(labels):
        member_reference = SourceExpressionMemberReference(
            source_order=source_order,
            label=label,
            chapter_scope=scope,
            part_scope=scope,
            subreferences=(),
        )
        coordinate_member = FinlandSourceCoordinateMember(
            source_order=source_order,
            label=label,
            parser_token_span=(source_order, source_order + 1),
            parser_char_span=(source_order, source_order + 1),
            source_byte_span=FinlandSourceByteSpan(
                (
                    (
                        source_byte_offset + source_order * 100,
                        source_byte_offset + source_order * 100 + 1,
                    ),
                )
            ),
            quote_hash=_digest(quote_fill if source_order == 0 else "f"),
        )
        target = LegalAddress(path=(("section", label),))
        payload = IRNode(
            kind=IRNodeKind.SECTION,
            label=label,
            text="byte-equal payload",
            attrs=dict(payload_attrs or {"kind": "same"}),
        )
        payload_value_root = member_effect._payload_value_root(payload)
        replace_value = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(target),
            payload=payload,  # ty: ignore[invalid-argument-type]
            contract=ExecutionContract(
                occupancy=OccupancyPolicy.same_slot_replace(),
                coverage=CoverageMode.EXACT,
                insert_order=None,
                placeholder=None,
            ),
        )
        replace_action_root = member_effect._replace_action_root(
            intent=replace_value,
            payload_value_root=payload_value_root,
        )
        expression = LegalExpressionRef(
            work=finland_sid_to_work_ref(request.profile.source_artifact_id),
            language=LanguageTag(value="sv"),
        )
        payload_digest = DigestWitness(
            digest_algorithm="sha256",
            digest="f" * 64,
        )
        binding = PayloadRealizationBinding(
            effect_occurrence_id=f"synthetic-effect-{label}",
            legal_target=target,
            payload_expression_ref=ExpressionAddressRef(
                expression=expression,
                address=target,
            ),
            payload_source_address=target,
            payload_source_unit_id=f"synthetic-unit-{label}",
            relation=PayloadRealizationRelation.IDENTICAL_ADDRESS,
            binding_status=PayloadRealizationBindingStatus.PROVED,
            payload_subtree_digest=payload_digest,
            proof_refs=(f"synthetic-proof-{label}",),
        )
        lookup = FinlandMemberPayloadLookupObservation(
            lookup_status="unique",
            body_lookup_status="unique",
            query=FinlandMemberPayloadLookupQuery(
                unit_kind="section",
                label=label,
                chapter=None,
                part=None,
            ),
            candidate_unit_ids=(binding.payload_source_unit_id,),
            payload_basis="body_inventory",
            binding=binding,
        )
        occurrence = formula_account.occurrence
        assert occurrence is not None
        binding_observation = FinlandMemberPayloadBindingObservation(
            formula_source_artifact_id=request.profile.source_artifact_id,
            formula_source_revision_id=occurrence.source_revision_id,
            formula_manifestation_id=occurrence.manifestation_id,
            formula_occurrence_id=occurrence.physical_occurrence_id,
            operation_address=target,
            binding=binding,
            lookup=lookup,
            native_source_digest=DigestWitness(
                digest_algorithm="sha256",
                digest=occurrence.source_revision_id[7:],
            ),
            payload_expression_digest=payload_digest,
        )
        coordinate_root = member_effect._coordinate_member_root(coordinate_member)
        member_identity = member_effect._member_identity_digest(
            request=request,
            label=label,
            byte_span=coordinate_member.source_byte_span.contiguous,
            quote_hash=coordinate_member.quote_hash,
            formula_account_root=formula_account.evidence_root,
            member_reference=member_reference,
            source_expression_observation_root=source_expression_root,
            coordinate_observation_root=coordinate_observation_root,
            coordinate_member_root=coordinate_root,
        )
        idempotence = FinlandExactReplaceIdempotenceProposition(
            member_identity=member_identity,
            source_expression_member_root=source_expression_member_root(member_reference),
            replace_action_root=replace_action_root,
            payload_value_root=payload_value_root,
            intent_kind=IntentKind.REPLACE,
            target_kind=FinlandExactReplaceTargetKind.NODE_TARGET,
            target_path=target.path,
            equality_rule=FinlandExactReplaceEqualityRule.PAYLOAD_EQUALS_SELECTED_PRESTATE,
        )
        member = FinlandAmendmentMemberEffect(
            label=label,
            member_identity=member_identity,
            source_byte_span=coordinate_member.source_byte_span.contiguous,
            quote_hash=coordinate_member.quote_hash,
            member_reference=member_reference,
            source_expression_observation_root=source_expression_root,
            coordinate_observation_root=coordinate_observation_root,
            coordinate_member=coordinate_member,
            payload_binding_observation=binding_observation,
            payload=payload,
            payload_value_root=payload_value_root,
            replace_intent=replace_value,
            disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
            detail="synthetic accepted member",
            idempotence_proposition=idempotence,
        )
        members.append(member)
        attempts.append(
            FinlandMemberPayloadLookupAttempt(
                source_order=source_order,
                member_label=label,
                chapter_scope=None,
                part_scope=None,
                member_reference=member_reference,
                payload_binding_observation=binding_observation,
                detached_payload=payload,
                payload_value_root=payload_value_root,
                failure=None,
                terminal=FinlandMemberPayloadLookupTerminal.OBSERVED,
            )
        )

    if with_excess:
        first_attempt = attempts[0]
        first_reference = first_attempt.member_reference
        assert first_reference is not None
        excess_reference = replace(
            first_reference,
            source_order=len(labels),
        )
        excess_observation = first_attempt.payload_binding_observation
        assert excess_observation is not None
        attempts.append(
            FinlandMemberPayloadLookupAttempt(
                source_order=len(labels),
                member_label=first_attempt.member_label,
                chapter_scope=None,
                part_scope=None,
                member_reference=excess_reference,
                payload_binding_observation=excess_observation,
                detached_payload=None,
                payload_value_root=None,
                failure=FinlandMemberPayloadLookupFailure(
                    phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                    exception_type="SyntheticExcess",
                    detail="retained out-of-denominator lookup attempt",
                ),
                terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
            )
        )

    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=len(labels),
        supplied_count=len(attempts),
        missing_count=0,
        attempts=tuple(attempts),
    )
    population = FinlandAmendmentMemberEffectPopulation(
        request=request,
        formula_account=formula_account,
        source_expression_observation_root=source_expression_root,
        coordinate_observation_root=coordinate_observation_root,
        members=tuple(members),
        coverage_total=len(members),
        coverage_owned=len(members),
        coverage_residual=0,
        payload_lookup_account=lookup_account,
        invalid_input_commitments=invalid_input_commitments,
    )
    check_finland_amendment_member_effect_population(population)
    return population


def _accepted_terminal(
    account: FinlandCompiledExactSectionReplaceAccount,
) -> CompiledExactSectionReplace:
    terminal = account.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    return terminal


def test_equal_action_source_members_have_distinct_occurrences() -> None:
    """W2A-OPEN-EQUAL-ACTION-SOURCE-MEMBERS witness."""

    first = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            source_byte_offset=100,
            quote_fill="d",
        )
    )
    second = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            source_byte_offset=200,
            quote_fill="e",
        )
    )
    first_terminal = _accepted_terminal(first)
    second_terminal = _accepted_terminal(second)
    first_occurrence = first_terminal.occurrence
    second_occurrence = second_terminal.occurrence

    assert first_occurrence.source.coordinate != second_occurrence.source.coordinate
    assert first_occurrence.source.coordinate.quote_hash != second_occurrence.source.coordinate.quote_hash
    assert first_occurrence.construction.replace_value == second_occurrence.construction.replace_value
    assert first_occurrence.construction.replace_action_root == second_occurrence.construction.replace_action_root
    assert first_occurrence.occurrence_id != second_occurrence.occurrence_id
    assert first.coverage.positive_terminal_total == 1
    assert second.coverage.positive_terminal_total == 1


def test_success_root_sorts_positive_pairs_and_account_sorts_residual_storage() -> None:
    commitments = (
        FinlandMemberInvalidInputCommitment(
            input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
            failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
            supplied_root=_digest("1"),
            recomputed_root=_digest("2"),
        ),
        FinlandMemberInvalidInputCommitment(
            input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
            failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
            supplied_root=_digest("3"),
            recomputed_root=_digest("4"),
        ),
    )
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            labels=("7", "8"),
            with_excess=True,
            invalid_input_commitments=commitments,
        )
    )
    assert len(account.upstream_residuals) == 3
    assert _success_pairs(tuple(reversed(account.member_terminals))) == _success_pairs(account.member_terminals)

    reordered = FinlandCompiledExactSectionReplaceAccount(
        source_population=account.source_population,
        member_terminals=account.member_terminals,
        upstream_residuals=tuple(reversed(account.upstream_residuals)),
        coverage=account.coverage,
    )
    assert reordered.successful_population_root == account.successful_population_root
    assert reordered.account_root == account.account_root


def test_duplicate_invalid_input_residuals_have_distinct_occurrences() -> None:
    """Duplicate checked residual units remain distinct account terminals."""

    commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root=_digest("1"),
        recomputed_root=_digest("2"),
    )
    population = _synthetic_population(
        labels=("7", "8"),
        invalid_input_commitments=(commitment, commitment),
    )
    account = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )

    assert len(account.member_terminals) == len(population.members)
    assert all(type(terminal) is NonPositiveMember for terminal in account.member_terminals)
    assert [terminal.disposition for terminal in account.member_terminals if type(terminal) is NonPositiveMember] == [
        FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
    ] * len(population.members)
    assert not any(type(terminal) is CompiledExactSectionReplace for terminal in account.member_terminals)

    residuals = account.upstream_residuals
    assert len(residuals) == 2
    assert all(type(residual) is ConservedUpstreamResidual for residual in residuals)
    assert all(residual.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT for residual in residuals)
    assert [residual.unit_occurrence_index for residual in residuals] == [0, 1]
    assert len({residual.residual_id for residual in residuals}) == 2
    assert [residual.invalid_input_commitment for residual in residuals] == [commitment, commitment]
    assert all(residual.excess_lookup_attempt is None for residual in residuals)

    assert account.coverage.input_member_total == len(population.members)
    assert account.coverage.member_terminal_total == len(population.members)
    assert account.coverage.positive_terminal_total == 0
    assert account.coverage.non_positive_terminal_total == len(population.members)
    assert account.coverage.upstream_residual_input_total == 2
    assert account.coverage.upstream_residual_terminal_total == 2
    assert account.coverage.output_terminal_total == len(population.members) + 2

    repeated = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    assert repeated.account_root == account.account_root
    assert repeated.successful_population_root == account.successful_population_root
    assert [residual.unit_occurrence_index for residual in repeated.upstream_residuals] == [0, 1]
    assert [residual.residual_id for residual in repeated.upstream_residuals] == [
        residual.residual_id for residual in residuals
    ]

    reordered = FinlandCompiledExactSectionReplaceAccount(
        source_population=account.source_population,
        member_terminals=account.member_terminals,
        upstream_residuals=tuple(reversed(residuals)),
        coverage=account.coverage,
    )
    assert sorted(residual.unit_occurrence_index for residual in reordered.upstream_residuals) == [0, 1]
    assert reordered.account_root == account.account_root
    assert reordered.successful_population_root == account.successful_population_root


def test_attrs_are_included_in_payload_action_and_account_commitments() -> None:
    baseline = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            payload_attrs={"semantic": "same", "attribute": "baseline"},
        )
    )
    perturbed = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            payload_attrs={"semantic": "same", "attribute": "perturbed"},
        )
    )
    baseline_terminal = _accepted_terminal(baseline)
    perturbed_terminal = _accepted_terminal(perturbed)

    assert (
        baseline_terminal.occurrence.construction.payload_value_root
        != perturbed_terminal.occurrence.construction.payload_value_root
    )
    assert (
        baseline_terminal.occurrence.construction.replace_action_root
        != perturbed_terminal.occurrence.construction.replace_action_root
    )
    assert baseline.account_root != perturbed.account_root
    # The source occurrence domain excludes the action root by contract.
    assert baseline_terminal.occurrence.occurrence_id == perturbed_terminal.occurrence.occurrence_id


def test_family_generic_request_is_eligible_without_statute_dispatch() -> None:
    account = adapt_finland_amendment_member_effect_population(
        checked_population=_synthetic_population(
            labels=("91",),
            affecting_work_id="2177/901",
            affected_work_id="2176/902",
        )
    )
    terminal = _accepted_terminal(account)
    assert terminal.occurrence.source.request.affecting_work_id == "2177/901"
    assert terminal.occurrence.source.request.affected_work_id == "2176/902"
    assert terminal.occurrence.source.member.label == "91"
    assert account.coverage.output_terminal_total == 1


def test_duplicate_intrinsic_source_member_is_collision_not_ordinal_repair() -> None:
    account = adapt_finland_amendment_member_effect_population(checked_population=_synthetic_population())
    terminal = _accepted_terminal(account)
    with pytest.raises(
        FinlandCompiledOccurrenceIntrinsicCollision,
        match="duplicate intrinsic source member",
    ):
        _success_pairs((terminal, terminal))


def test_occurrence_account_is_stable_across_python_hash_seeds() -> None:
    repository = Path(__file__).resolve().parents[1]
    script = """
from tests.test_fi_compiled_exact_section_replace_determinism import _synthetic_population
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population

account = adapt_finland_amendment_member_effect_population(
    checked_population=_synthetic_population(labels=(\"7\", \"8\"), with_excess=True)
)
print(account.account_root)
print(account.successful_population_root)
print(\"|\".join(
    terminal.occurrence.occurrence_id
    for terminal in account.member_terminals
    if type(terminal).__name__ == \"CompiledExactSectionReplace\"
))
"""
    outputs: list[str] = []
    for seed in ("1", "17", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=repository,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout)
    assert outputs[0] == outputs[1] == outputs[2]


def test_checker_canonical_encoder_rejects_surrogate_mapping_keys() -> None:
    """The checker and producer reject the same non-scalar mapping key."""

    value = {"\ud800": "value"}

    with pytest.raises(CanonicalJsonError, match="surrogate code point"):
        canonical_json_bytes(value)

    with pytest.raises(_VerificationFailure) as checker_error:
        _canonical_bytes(value)
    assert checker_error.value.code is FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE
