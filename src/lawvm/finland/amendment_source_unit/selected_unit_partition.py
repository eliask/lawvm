"""Selected whole-section Replace unit as the invocation's parser/operation partition.

On a maintained selected-family invocation the predecessor normalization that
produces ``ParserOperationPartitionAgreement`` is poisoned. The source-unit
compiler owns member meaning instead, and the ordinary-remainder account
conserves the source population outside that unit. This module retains the
operands the producer actually supplied to the unit compiler and checker, and
one checker that recomputes the plan, unit and remainder relations from those
operands alone.

The checker is the owning relation for both the producer and an untrusted
receiving boundary. A retained result is evidence about its operands; it
grants no mutation, replay or serving authority.
"""

from dataclasses import dataclass
from typing import ClassVar, final

from lawvm.core.source_witness import SourceWitness
from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
    FinlandAmendmentUnitCompilationCheckOutcome,
    FinlandAmendmentUnitCompilationCheckResult,
    check_finland_amendment_whole_section_replace_compilation,
)
from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
)
from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
)
from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
    FinlandAmendmentUnitClosedEvidence,
)
from lawvm.finland.compiler_source_selection.construct_process_handoff import (
    maintained_selected_family_requirement_set,
)
from lawvm.finland.compiler_source_selection.process_handoff import (
    SelectedHandoffReady,
    seed_selected_compilation_binding,
)
from lawvm.finland.parser_operation_partition_check import (
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionAgreement,
    ParserOperationPartitionDisagreement,
    ParserOperationPartitionResult,
)
from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
    FinlandSourceCompilationPlanCheckOutcome,
    FinlandSourceCompilationPlanCheckResult,
    check_finland_source_compilation_plan,
)
from lawvm.finland.source_compilation_plan.handoff_bundle import (
    FinlandSelectedFamilyProcessHandoffBundle,
)
from lawvm.finland.source_compilation_plan.ordinary_remainder import (
    FinlandAmendmentVerticalOrdinaryRemainderAccount,
    FinlandAmendmentVerticalOrdinaryRemainderOutcome,
    check_finland_amendment_vertical_ordinary_remainder_v0,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanAccount,
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSelectedUnitPartitionInputs:
    """Exact operands the producer supplied to the selected unit compiler.

    ``handoff_bundle`` is the request handoff the invocation received;
    ``ready`` is the verified selected read; the remaining fields are the
    plan, closed evidence and unit products of that one attempt. Check
    results are not operands: the checker derives them.
    """

    amendment_id: str
    parent_id: str
    handoff_bundle: FinlandSelectedFamilyProcessHandoffBundle
    ready: SelectedHandoffReady
    plan_account: FinlandAmendmentVerticalPlanAccount
    requirement_id: str
    closed_evidence: FinlandAmendmentUnitClosedEvidence
    unit_value: FinlandAmendmentCompilationValue | None
    unit_account: FinlandAmendmentSourceUnitCompilationAccount

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("amendment_id", self.amendment_id),
            ("parent_id", self.parent_id),
            ("requirement_id", self.requirement_id),
        ):
            if type(value) is not str or not value:
                raise ValueError(f"selected unit partition {field_name} must be exact text")
        if type(self.handoff_bundle) is not FinlandSelectedFamilyProcessHandoffBundle:
            raise TypeError("selected unit partition requires the exact handoff bundle")
        if type(self.ready) is not SelectedHandoffReady:
            raise TypeError("selected unit partition requires the exact selected read")
        if type(self.plan_account) is not FinlandAmendmentVerticalPlanAccount:
            raise TypeError("selected unit partition requires the exact plan account")
        if type(self.closed_evidence) is not FinlandAmendmentUnitClosedEvidence:
            raise TypeError("selected unit partition requires exact closed evidence")
        if self.unit_value is not None and type(self.unit_value) is not (
            FinlandAmendmentCompilationValue
        ):
            raise TypeError("selected unit partition value must be exact")
        if type(self.unit_account) is not FinlandAmendmentSourceUnitCompilationAccount:
            raise TypeError("selected unit partition requires the exact unit account")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSelectedUnitPartitionAgreement:
    """The selected unit owns every in-scope member; the ordinary remainder is empty."""

    inputs: FinlandSelectedUnitPartitionInputs
    plan_check: FinlandSourceCompilationPlanCheckResult
    unit_check: FinlandAmendmentUnitCompilationCheckResult
    ordinary_remainder: FinlandAmendmentVerticalOrdinaryRemainderAccount

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def unit_value(self) -> FinlandAmendmentCompilationValue:
        value = self.inputs.unit_value
        if value is None:
            raise RuntimeError("selected unit partition agreement lost its unit value")
        return value


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandSelectedUnitPartitionDisagreement:
    """The selected unit or its remainder did not establish the partition."""

    inputs: FinlandSelectedUnitPartitionInputs
    plan_check: FinlandSourceCompilationPlanCheckResult
    # None only when the selected read has no source witness to check against.
    unit_check: FinlandAmendmentUnitCompilationCheckResult | None
    ordinary_remainder: FinlandAmendmentVerticalOrdinaryRemainderAccount | None
    violations: tuple[str, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.violations) is not tuple or not self.violations:
            raise ValueError("selected unit partition disagreement requires violations")


type FinlandSelectedUnitPartitionResult = (
    FinlandSelectedUnitPartitionAgreement | FinlandSelectedUnitPartitionDisagreement
)

# One parser/operation partition row per source invocation: the predecessor
# normalization partition, or the selected unit partition on a maintained
# selected-family invocation.
type FinlandSourcePartitionResult = (
    ParserOperationPartitionResult | FinlandSelectedUnitPartitionResult
)

SELECTED_UNIT_PARTITION_RESULT_TYPES: tuple[type, ...] = (
    FinlandSelectedUnitPartitionAgreement,
    FinlandSelectedUnitPartitionDisagreement,
)
SOURCE_PARTITION_RESULT_TYPES: tuple[type, ...] = (
    ParserOperationPartitionAgreement,
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionDisagreement,
    *SELECTED_UNIT_PARTITION_RESULT_TYPES,
)


def check_finland_selected_unit_partition(
    inputs: FinlandSelectedUnitPartitionInputs,
) -> FinlandSelectedUnitPartitionResult:
    """Recompute plan, unit and ordinary-remainder relations from retained operands.

    The obligation comes from the maintained requirement registry for the
    exact amending/affected pair, never from a caller-supplied outcome. The
    plan check is recomputed against a fresh binding seeded from the retained
    handoff; the unit check and remainder consume that fresh plan check.
    """

    if type(inputs) is not FinlandSelectedUnitPartitionInputs:
        raise TypeError("selected unit partition check requires exact inputs")
    violations: list[str] = []
    bundle = inputs.handoff_bundle
    requirement_set = bundle.selection_computation.requirement_set
    maintained = maintained_selected_family_requirement_set(
        amendment_id=inputs.amendment_id,
        parent_id=inputs.parent_id,
    )
    if maintained is None:
        violations.append("pair_not_maintained_selected_family")
    elif maintained != requirement_set:
        violations.append("handoff_requirement_set_not_maintained")
    if (
        requirement_set.claim.amending_work_id != inputs.amendment_id
        or requirement_set.claim.affected_work_id != inputs.parent_id
    ):
        violations.append("handoff_claim_foreign_pair")
    if len(requirement_set.requirements) != 1 or (
        requirement_set.requirements[0].requirement_id != inputs.requirement_id
    ):
        violations.append("requirement_id_not_sole_handoff_requirement")
    fresh_binding = seed_selected_compilation_binding(
        bundle,
        amendment_id=inputs.amendment_id,
        parent_id=inputs.parent_id,
    )
    plan_check = check_finland_source_compilation_plan(
        bundle=bundle,
        plan_account=inputs.plan_account,
        binding=fresh_binding,
        ready=inputs.ready,
    )
    witness = inputs.ready.source_read_witness
    if type(witness) is not SourceWitness:
        violations.append("ready_source_witness_species")
        return FinlandSelectedUnitPartitionDisagreement(
            inputs=inputs,
            plan_check=plan_check,
            unit_check=None,
            ordinary_remainder=None,
            violations=tuple(dict.fromkeys(violations)),
        )
    unit_check = check_finland_amendment_whole_section_replace_compilation(
        plan_account=inputs.plan_account,
        plan_check=plan_check,
        ready=inputs.ready,
        input_computation=bundle.staged_admission.input_computation,
        owned_bytes=inputs.ready.xml_bytes,
        source_witness=witness,
        producer_value=inputs.unit_value,
        producer_account=inputs.unit_account,
        requirement_id=inputs.requirement_id,
        closed_evidence=inputs.closed_evidence,
    )
    remainder = check_finland_amendment_vertical_ordinary_remainder_v0(
        plan_account=inputs.plan_account,
        plan_check=plan_check,
        unit_account=inputs.unit_account,
        unit_check=unit_check,
        receiving_agreement=inputs.closed_evidence.receiving_agreement,
        eligibility_agreement=inputs.closed_evidence.eligibility_agreement,
        ordinary_op_count=0,
    )
    if plan_check.outcome is not FinlandSourceCompilationPlanCheckOutcome.AGREED:
        violations.append(f"plan_check:{plan_check.outcome.value}")
    if inputs.unit_account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        violations.append(f"unit_account:{inputs.unit_account.outcome.value}")
    if inputs.unit_value is None or inputs.unit_account.value is not inputs.unit_value:
        violations.append("unit_value_not_account_value")
    if inputs.unit_account.selected_input_root != inputs.ready.selected_input.input_root:
        violations.append("unit_selected_input_not_ready_input")
    if unit_check.outcome is not FinlandAmendmentUnitCompilationCheckOutcome.AGREED:
        violations.append(f"unit_check:{unit_check.outcome.value}")
    if remainder.outcome is not FinlandAmendmentVerticalOrdinaryRemainderOutcome.PASS:
        violations.append(f"ordinary_remainder:{remainder.outcome.value}")
    if violations:
        return FinlandSelectedUnitPartitionDisagreement(
            inputs=inputs,
            plan_check=plan_check,
            unit_check=unit_check,
            ordinary_remainder=remainder,
            violations=tuple(dict.fromkeys(violations)),
        )
    return FinlandSelectedUnitPartitionAgreement(
        inputs=inputs,
        plan_check=plan_check,
        unit_check=unit_check,
        ordinary_remainder=remainder,
    )


__all__ = (
    "SELECTED_UNIT_PARTITION_RESULT_TYPES",
    "SOURCE_PARTITION_RESULT_TYPES",
    "FinlandSelectedUnitPartitionAgreement",
    "FinlandSelectedUnitPartitionDisagreement",
    "FinlandSelectedUnitPartitionInputs",
    "FinlandSelectedUnitPartitionResult",
    "FinlandSourcePartitionResult",
    "check_finland_selected_unit_partition",
)
