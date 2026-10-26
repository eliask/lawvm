"""Process WAIST #1 selected-compiler-source handoff.

Validates the retained staged admission against the receiving process
invocation and completes one §13.3 selected compilation terminal. Does not
mint replay authority; CONSUMABLE is not mutation authorization.
"""


from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from lawvm.core.compile_result import StrictProfile

if TYPE_CHECKING:
    from lawvm.finland.amendment_source_unit.check_whole_section_replace_compilation import (
        FinlandAmendmentUnitCompilationCheckResult,
    )
    from lawvm.finland.amendment_source_unit.compilation_account import (
        FinlandAmendmentSourceUnitCompilationAccount,
    )
    from lawvm.finland.amendment_source_unit.incumbent_comparison import (
        FinlandAmendmentUnitIncumbentComparisonAccount,
    )
    from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
        FinlandSourceCompilationPlanCheckResult,
    )
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )
    from lawvm.finland.source_compilation_plan.ordinary_remainder import (
        FinlandAmendmentVerticalOrdinaryRemainderAccount,
    )
    from lawvm.finland.source_compilation_plan.plan_account import (
        FinlandAmendmentVerticalPlanAccount,
    )
from lawvm.core.source_acquisition import SourceBundleAdmission
from lawvm.core.source_read_result import SourceReadProduced, SourceReadResult
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.finland.compiler_source_selection.admit_staged_input import (
    StagedCompilerSourceAdmission,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.check_selected_read import (
    check_selected_source_read_binding,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputOutcome,
    SelectedCompilerSourceInput,
    bind_effective_policy_on_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.consume_selected_input import (
    isolate_raw_source_correction_disposition,
)
from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    OpenSelectedCompilerSourceCompilationSlot,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    bind_policy_on_open_slot,
    complete_open_selected_compilation_account,
    seed_open_selected_compilation_account,
)
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
)
from lawvm.finland.compiler_source_selection.staged_selected_read import (
    validate_selected_staged_source,
)
from lawvm.finland.expression_lane import (
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.statute import StatuteContext
from lawvm.finland.transparent_store import (
    FiStagedSourceBindingInvalid,
    validate_fi_staged_source_binding,
)


def _finland_work_canonical_id(value: str) -> str:
    """Normalize year/num and num/year Finland ids to one work canonical id."""
    if "/" not in value:
        return value
    left, right = value.split("/", 1)
    if left.isdigit() and right.isdigit():
        if len(left) == 4:
            return finland_sid_to_work_ref(value).canonical_id
        if len(right) == 4:
            return finland_sid_to_work_ref(f"{right}/{left}").canonical_id
    return value


@dataclass(slots=True)
class SelectedCompilationAttemptBinding:
    """Mutable selected-attempt owner for one bound process invocation.

    Attempt identity is this binding object. Optional sinks mirror by that
    identity (``mirror_sink_index``), never by work-pair equality and never by
    truncating unrelated rows.
    """

    handoff: StagedCompilerSourceAdmission
    slot: OpenSelectedCompilerSourceCompilationSlot
    account: SelectedCompilerSourceCompilationAccount | None = None
    unpublished_terminal: SelectedCompilerSourceCompilationAccount | None = None
    effective_profile: StrictProfile | None = None
    mirror_sink_index: int | None = None
    # Optional retained selection computation bundle for plan construction.
    selected_family_handoff_bundle: (
        "FinlandSelectedFamilyProcessHandoffBundle | None"
    ) = None
    # Shadow plan / unit / ordinary-remainder retention (evidence only).
    selected_handoff_ready: "SelectedHandoffReady | None" = None
    amendment_vertical_plan_account: "FinlandAmendmentVerticalPlanAccount | None" = None
    amendment_vertical_plan_check: "FinlandSourceCompilationPlanCheckResult | None" = None
    amendment_source_unit_account: (
        "FinlandAmendmentSourceUnitCompilationAccount | None"
    ) = None
    amendment_source_unit_check: "FinlandAmendmentUnitCompilationCheckResult | None" = None
    ordinary_remainder_account: (
        "FinlandAmendmentVerticalOrdinaryRemainderAccount | None"
    ) = None
    unit_incumbent_comparison_account: (
        "FinlandAmendmentUnitIncumbentComparisonAccount | None"
    ) = None

    @property
    def staged_result(self) -> SourceReadResult:
        return self.handoff.staged_result

    @property
    def read_account(self) -> SelectedSourceReadAccount:
        return self.handoff.input_computation.read_account

    def ensure_open(self) -> OpenSelectedCompilerSourceCompilationSlot:
        if self.account is not None or self.unpublished_terminal is not None:
            raise RuntimeError(
                "selected compilation binding already completed; refusing second seed"
            )
        return self.slot

    def stage_terminal(
        self, account: SelectedCompilerSourceCompilationAccount
    ) -> SelectedCompilerSourceCompilationAccount:
        """Hold one terminal until fallible result construction succeeds."""
        if self.account is not None:
            raise RuntimeError(
                "selected compilation terminal already published; refusing restage"
            )
        if type(account) is not SelectedCompilerSourceCompilationAccount:
            raise TypeError(
                "staged terminal must be SelectedCompilerSourceCompilationAccount"
            )
        self.unpublished_terminal = account
        return account

    def publish_staged_terminal(self) -> SelectedCompilerSourceCompilationAccount:
        """Publish the staged terminal once after successful result construction."""
        if self.account is not None:
            return self.account
        if self.unpublished_terminal is None:
            raise RuntimeError("selected compilation has no staged terminal to publish")
        self.account = self.unpublished_terminal
        self.unpublished_terminal = None
        return self.account

    def complete(
        self,
        *,
        outcome: SelectedSourceCompilationOutcome,
        detail: str | None = None,
        occurrence_population_root: str | None = None,
        occurrence_owner_commitment_root: str | None = None,
        occurrence_ids: tuple[str, ...] | None = None,
    ) -> SelectedCompilerSourceCompilationAccount:
        if self.account is not None:
            return self.account
        if self.unpublished_terminal is not None:
            raise RuntimeError(
                "selected compilation has an unpublished staged terminal; "
                "publish or discard before completing"
            )
        account = complete_open_selected_compilation_account(
            self.slot,
            outcome=outcome,
            detail=detail,
            occurrence_population_root=occurrence_population_root,
            occurrence_owner_commitment_root=occurrence_owner_commitment_root,
            occurrence_ids=occurrence_ids,
            staged_result=self.staged_result,
            read_account=self.read_account,
        )
        self.account = account
        return account


def seed_selected_compilation_binding(
    handoff: "StagedCompilerSourceAdmission | FinlandSelectedFamilyProcessHandoffBundle",
    *,
    amendment_id: str,
    parent_id: str,
) -> SelectedCompilationAttemptBinding:
    """Seed the open §13.3 slot from the request handoff (before resolve)."""
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
        staged_admission_from_selected_family_handoff,
    )

    admission = staged_admission_from_selected_family_handoff(handoff)
    use = admission.input_computation.read_account.request.selected_use
    selected_id = use.selected_amendment_id or amendment_id
    affected = use.work_binding_affected or parent_id
    if not selected_id:
        selected_id = amendment_id
    if not affected:
        affected = parent_id if parent_id else amendment_id
    slot = seed_open_selected_compilation_account(
        selected_amendment_id=selected_id,
        parent_id=affected if affected else parent_id or selected_id,
    )
    read_root = admission.input_computation.read_account.account_root
    input_root = (
        admission.input_computation.input.input_root
        if admission.input_computation.input is not None
        else None
    )
    slot = replace(
        slot,
        read_account_root=read_root,
        input_root=input_root,
        parent_id=parent_id if parent_id else slot.parent_id,
    )
    bundle = handoff if type(handoff) is FinlandSelectedFamilyProcessHandoffBundle else None
    return SelectedCompilationAttemptBinding(
        handoff=admission,
        slot=slot,
        selected_family_handoff_bundle=bundle,
    )


def raise_selected_compilation_failure(
    binding: SelectedCompilationAttemptBinding,
    *,
    outcome: SelectedSourceCompilationOutcome,
    detail: str,
    cause: BaseException | None = None,
) -> None:
    account = binding.complete(outcome=outcome, detail=detail)
    failure = SelectedCompilerSourceCompilationFailure(
        account=account,
        staged_result=binding.staged_result,
        read_account=binding.read_account,
        detail=detail,
    )
    if cause is not None:
        raise failure from cause
    raise failure


@dataclass(frozen=True, slots=True)
class SelectedHandoffGateRefusal:
    """Named selected-lane refusal completed before PAC acquire."""

    outcome: SelectedSourceCompilationOutcome
    detail: str


@dataclass(frozen=True, slots=True)
class SelectedHandoffReady:
    """Verified selected bytes ready for ProcessAcquisitionContext inject."""

    xml_bytes: bytes
    source_read_witness: SourceWitness | DigestWitness
    source_admission: SourceBundleAdmission
    effective_profile: StrictProfile
    selected_input: SelectedCompilerSourceInput


@dataclass(frozen=True, slots=True)
class RetainedStagedValidationJoin:
    """Bytes/witness/admission joined from the retained staged validation."""

    xml_bytes: bytes
    source_read_witness: SourceWitness
    source_admission: SourceBundleAdmission | None


def _envelope_outcome_consistency_error(
    handoff: StagedCompilerSourceAdmission,
) -> str | None:
    """Refuse contradictory produced/refusal flags beside a CONSUMABLE claim."""
    computation = handoff.input_computation
    if computation.outcome is CompilerSourceInputOutcome.CONSUMABLE:
        if not handoff.staged_result_produced:
            return (
                "CONSUMABLE handoff contradicts staged_result_produced=False"
            )
        if handoff.refusal_kind is not None or handoff.refusal_detail is not None:
            return (
                "CONSUMABLE handoff contradicts non-None refusal_kind/detail"
            )
        if computation.input is None:
            return "CONSUMABLE handoff requires non-None nominal input"
    elif handoff.staged_result_produced and computation.input is not None:
        if handoff.refusal_kind is not None or handoff.refusal_detail is not None:
            return "produced handoff contradicts non-None refusal fields"
    return None


def _join_retained_staged_validation(
    handoff: StagedCompilerSourceAdmission,
) -> SelectedHandoffGateRefusal | RetainedStagedValidationJoin:
    """Validate retained staged result; join its bytes/witness/admission."""
    request = handoff.input_computation.read_account.request
    validated = validate_selected_staged_source(request, handoff.staged_result)
    if validated.attempt.outcome is SelectedSourceAttemptOutcome.UNAVAILABLE:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
            detail=(
                validated.refusal_detail
                or validated.refusal_kind
                or "retained staged result is unavailable"
            ),
        )
    if validated.attempt.outcome is not SelectedSourceAttemptOutcome.PRODUCED:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                validated.refusal_detail
                or validated.refusal_kind
                or "retained staged result is contradicted"
            ),
        )
    if validated.owned_bytes is None or validated.source_witness is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="retained staged PRODUCED result missing bytes or witness",
        )

    produced = validated.owned_bytes
    witness = validated.source_witness
    admission = validated.source_admission

    if handoff.owned_bytes is not None and handoff.owned_bytes != produced:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="handoff owned_bytes disagree with retained staged produced bytes",
        )
    if (
        handoff.input_computation.input is not None
        and handoff.input_computation.input.owned_bytes != produced
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="nominal input owned_bytes disagree with retained staged produced bytes",
        )
    if handoff.source_witness is not None and handoff.source_witness != witness:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="handoff source_witness disagrees with retained staged witness",
        )
    if (
        handoff.input_computation.input is not None
        and handoff.input_computation.input.source_witness != witness
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="nominal input source_witness disagrees with retained staged witness",
        )
    if (
        handoff.source_admission is not None
        and admission is not None
        and handoff.source_admission != admission
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="handoff source_admission disagrees with retained staged admission",
        )
    if type(handoff.staged_result.value) is SourceReadProduced:
        if handoff.staged_result.value.data != produced:
            return SelectedHandoffGateRefusal(
                outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
                detail="staged SourceReadProduced bytes disagree with validated bytes",
            )
    return RetainedStagedValidationJoin(
        xml_bytes=produced,
        source_read_witness=witness,
        source_admission=admission,
    )


def evaluate_selected_process_handoff_gates(
    *,
    binding: SelectedCompilationAttemptBinding,
    amendment_id: str,
    parent_id: str,
    ctx: StatuteContext,
    strict_profile: StrictProfile | None,
    expression_source_pair: FinlandExpressionSourcePair | None,
    expression_source_gap: FinlandExpressionSourceGap | None,
) -> SelectedHandoffGateRefusal | SelectedHandoffReady:
    """Run §§1–3 handoff gates. Caller must not PAC-acquire on refusal."""
    handoff = binding.handoff
    slot = binding.ensure_open()
    use = handoff.input_computation.read_account.request.selected_use

    if expression_source_pair is not None or expression_source_gap is not None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane refuses expression_source_pair and "
                "expression_source_gap (initial selected-instruction family)"
            ),
        )

    if strict_profile is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires an explicit StrictProfile "
                "(no default substitution)"
            ),
        )

    consistency_error = _envelope_outcome_consistency_error(handoff)
    if consistency_error is not None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=consistency_error,
        )

    joined = _join_retained_staged_validation(handoff)
    if isinstance(joined, SelectedHandoffGateRefusal):
        return joined
    if type(joined) is not RetainedStagedValidationJoin:
        raise TypeError("retained staged join returned an unregistered carrier")
    xml_bytes = joined.xml_bytes
    joined_witness = joined.source_read_witness
    joined_admission = joined.source_admission

    if use.selected_amendment_id != amendment_id:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected amendment_id disagrees with process amendment_id: "
                f"{use.selected_amendment_id!r} != {amendment_id!r}"
            ),
        )

    if use.work_binding_affected != parent_id:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected affected work disagrees with process parent_id: "
                f"{use.work_binding_affected!r} != {parent_id!r}"
            ),
        )

    if ctx.id and _finland_work_canonical_id(ctx.id) != _finland_work_canonical_id(
        parent_id
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "statute context id disagrees with process parent_id: "
                f"{ctx.id!r} != {parent_id!r}"
            ),
        )

    if use.role != "amendment_instruction_source":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=f"unsupported selected instruction role: {use.role!r}",
        )
    if use.expression_language != "fi":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires expression_language='fi'; "
                f"got {use.expression_language!r}"
            ),
        )
    if use.source_unit_scope != "amendment_instruction_xml":
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            detail=(
                "bound selected lane requires amendment_instruction_xml scope; "
                f"got {use.source_unit_scope!r}"
            ),
        )

    read_violations = check_selected_source_read_binding(
        handoff.input_computation.read_account
    )
    if read_violations:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected read binding check failed: "
                + ",".join(v.value for v in read_violations)
            ),
        )

    outcome = handoff.input_computation.outcome
    selected_input = handoff.input_computation.input
    if outcome is not CompilerSourceInputOutcome.CONSUMABLE:
        mapped = (
            SelectedSourceCompilationOutcome.READ_UNAVAILABLE
            if outcome is CompilerSourceInputOutcome.READ_UNAVAILABLE
            else SelectedSourceCompilationOutcome.READ_CONTRADICTED
            if outcome is CompilerSourceInputOutcome.READ_CONTRADICTED
            else SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
        )
        return SelectedHandoffGateRefusal(
            outcome=mapped,
            detail=(
                handoff.refusal_detail
                or f"selected handoff is not CONSUMABLE ({outcome.value})"
            ),
        )

    input_violations = check_selected_compiler_source_input(
        handoff.input_computation,
        owned_bytes=xml_bytes,
        source_witness=joined_witness,
    )
    if input_violations:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=(
                "selected compiler-source input check failed: "
                + ",".join(v.value for v in input_violations)
            ),
        )
    if selected_input is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="CONSUMABLE handoff requires non-None nominal input",
        )
    source_admission = (
        joined_admission if joined_admission is not None else handoff.source_admission
    )
    if source_admission is None:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
            detail="CONSUMABLE handoff requires staged witness and source admission",
        )

    if content_digest_witness(xml_bytes).digest != selected_input.observed_content_digest:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="selected owned bytes disagree with observed content digest",
        )
    if not selected_input.content_digest_matches_selected_use():
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="selected input digest disagrees with selected use",
        )

    try:
        validate_fi_staged_source_binding(
            artifact_id=amendment_id,
            source_bytes=xml_bytes,
            staged_source_witness=joined_witness,
            source_admission=source_admission,
        )
    except FiStagedSourceBindingInvalid as exc:
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail=f"staged source identity failed: {exc}",
        )

    effective = isolate_raw_source_correction_disposition(strict_profile)
    policy_bound_input = bind_effective_policy_on_selected_compiler_source_input(
        selected_input,
        effective_policy_fingerprint=effective.fingerprint_payload(),
    )
    # Occurrence population is bound later from the canonical source-occurrence
    # owner (SourceExpressionPopulation / formula account) after parse — not
    # from selected-use roots at PAC inject time.
    binding.slot = bind_policy_on_open_slot(
        slot,
        strict_profile=effective,
        input_root=policy_bound_input.input_root,
        read_account_root=policy_bound_input.read_account_root,
    )
    binding.effective_profile = effective
    if (
        binding.slot.effective_policy_fingerprint
        != policy_bound_input.effective_policy_fingerprint
    ):
        return SelectedHandoffGateRefusal(
            outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
            detail="seed/input/account effective policy fingerprints disagree",
        )
    return SelectedHandoffReady(
        xml_bytes=xml_bytes,
        source_read_witness=joined_witness,
        source_admission=source_admission,
        effective_profile=effective,
        selected_input=policy_bound_input,
    )


def complete_selected_binding_for_exception(
    binding: SelectedCompilationAttemptBinding,
    error: BaseException,
) -> SelectedCompilerSourceCompilationAccount:
    """Complete the still-open attempt once after a post-seed raise.

    Never revises a published terminal. Discards an unpublished staged
    terminal so the failure owns CompilationUnavailable.
    """
    if binding.account is not None:
        return binding.account
    binding.unpublished_terminal = None
    detail = f"{type(error).__name__}: {error}"
    return binding.complete(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
        detail=detail[:400],
    )


def mirror_selected_account_to_sink(
    binding: SelectedCompilationAttemptBinding,
    sink: list[SelectedCompilerSourceCompilationAccount] | None,
) -> None:
    """Mirror this attempt's published terminal; preserve unrelated sink rows."""
    if sink is None:
        return
    account = binding.account
    if account is None:
        return
    index = binding.mirror_sink_index
    if index is not None and 0 <= index < len(sink):
        sink[index] = account
        return
    for existing_index, existing in enumerate(sink):
        if existing is account:
            binding.mirror_sink_index = existing_index
            return
    sink.append(account)
    binding.mirror_sink_index = len(sink) - 1


def publish_selected_compilation_terminal(
    binding: SelectedCompilationAttemptBinding | None,
    *,
    result_builder_accounts: tuple[SelectedCompilerSourceCompilationAccount, ...] | None,
    sink: list[SelectedCompilerSourceCompilationAccount] | None,
    outcome: SelectedSourceCompilationOutcome,
    detail: str | None = None,
) -> tuple[SelectedCompilerSourceCompilationAccount, ...] | None:
    """Complete at most one selected terminal and mirror it.

    Returns the accounts tuple to assign onto the result builder, or None when
    there is no selected binding.
    """
    if binding is None:
        return result_builder_accounts
    account = binding.complete(outcome=outcome, detail=detail)
    mirror_selected_account_to_sink(binding, sink)
    return (account,)
